#!/usr/bin/python3
"""Hold a key to dictate into the focused X11 application."""
import audioop
import base64
import json
import os
import queue
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from selection import ClipboardBackup, TextSelection
from overlay import Gdk, GLib, Gtk, Overlay
from glow import RecordingGlow
from history import DictationHistory
from priority import ScopePauseGuard
from gi.repository import GdkX11, Gio
from Xlib import X, XK, display, error
from Xlib.ext import xfixes, xinput
from Xlib.protocol.event import KeyPress, KeyRelease


PASTE_TIMEOUT_MS = 1800


def paste_shortcut(wm_class):
    names = tuple(name.lower() for name in (wm_class or ()))
    if any(name in ("xterm", "uxterm", "rxvt", "urxvt", "urxvtc", "rxvt-unicode") for name in names):
        return ()
    terminals = ("terminal", "kitty", "alacritty", "ghostty", "wezterm", "tilix", "konsole", "terminator", "foot")
    if any(terminal in name for name in names for terminal in terminals):
        return (XK.XK_Control_L, XK.XK_Shift_L, XK.XK_v)
    return (XK.XK_Control_L, XK.XK_v)


def is_chrome(wm_class):
    return any(name.lower() in ("google-chrome", "google-chrome-beta", "google-chrome-unstable",
                                "chromium", "chromium-browser") for name in wm_class)


class Recording:
    def __init__(self, app, target):
        self.app = app
        self.started = time.monotonic()
        self.released = None
        self.finished = False
        self.got_final = False
        self.last_partial = ""
        self.unsafe = False
        app.retarget(self, target)
        self.clipboard_generation = app.clipboard_generation
        self.clipboard_owner = app.x.get_selection_owner(app.selection.atom)
        if app.pending_backup is not None and self.clipboard_owner == app.selection.window:
            # Keep serving the first paste until its client reads it or it expires.
            self.backup = app.pending_backup
            self.clipboard_owner = app.selection.window if self.backup.values else X.NONE
        else:
            # A restored selection already has a complete byte-for-byte
            # snapshot. Avoid converting it again through our own reader.
            saved = app.selection.saved if self.clipboard_owner == app.selection.window else None
            self.backup = ClipboardBackup(app.clipboard, app.x, self.clipboard_owner, saved)
        self.cancelled = False
        self.audio = queue.Queue(maxsize=7500)  # Five minutes at 40 ms per block.
        self.worker = self.mic = None
        try:
            self.mic = subprocess.Popen([
                "parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1",
                "--latency-msec=40", "--process-time-msec=20",
            ], stdout=subprocess.PIPE)
            self.worker = app.get_worker()
        except OSError:
            self.close()
            raise
        for target in (self.capture, self.feed, self.read_result):
            threading.Thread(target=target, daemon=True).start()

    def post(self, callback, *args):
        def deliver():
            if self.app.recording is self:
                callback(*args)
            return False
        GLib.idle_add(deliver)

    def capture(self):
        carry = b""
        try:
            while data := self.mic.stdout.read(1280):
                data = carry + data
                aligned = len(data) & ~1
                self.audio.put_nowait(data[:aligned])
                if aligned:
                    self.post(self.app.audio_level, audioop.rms(data[:aligned], 2))
                carry = data[aligned:]
            if self.released is None:
                self.post(self.app.failure, "Microphone disconnected")
        except queue.Full:
            self.post(self.app.failure, "Recording buffer full")
        finally:
            self.mic.stdout.close()
            self.mic.wait()
            try:
                self.audio.put_nowait(None)
            except queue.Full:
                pass

    def feed(self):
        try:
            pipe = self.worker.stdin
            pipe.write(b":start\n")
            while not self.finished:
                data = self.audio.get()
                if data is None:
                    if not self.cancelled and not self.finished:
                        self.app.priority_guard.pause()
                    pipe.write(b":finish\n")
                    pipe.flush()
                    break
                pipe.write(base64.b64encode(data) + b"\n")
                pipe.flush()
        except (BrokenPipeError, OSError):
            pass

    def read_result(self):
        try:
            for line in self.worker.stdout:
                event = json.loads(line)
                if event["type"] == "progress":
                    self.post(self.app.engine_progress, event["text"])
                elif event["type"] == "partial":
                    self.post(self.app.partial, event["text"])
                elif event["type"] == "final":
                    self.got_final = True
                    self.post(self.app.commit, event["text"])
                    return
        except (ValueError, KeyError, OSError):
            pass
        finally:
            self.app.priority_guard.resume()
        self.post(self.app.failure, "Speech engine unavailable · check service log")

    def release(self):
        self.released = time.monotonic()
        self.app.glow.stop()
        self.mic.terminate()

    def close(self):
        self.finished = True
        self.app.priority_guard.resume()
        if self.mic and self.mic.poll() is None:
            self.mic.terminate()
            self.mic.wait()
        if self.worker and not self.got_final:
            self.app.stop_worker()


class Dictation:
    def __init__(self):
        self.x = display.Display()
        self.root = self.x.screen().root
        self.active_atom = self.x.intern_atom("_NET_ACTIVE_WINDOW")
        def keycode(name):
            return self.x.keysym_to_keycode(XK.string_to_keysym(name))
        self.alt = keycode("Alt_L")
        self.supers = {keycode("Super_L"), keycode("Super_R")} - {0}
        self.controls = {keycode("Control_L"), keycode("Control_R")}
        self.shifts = {keycode("Shift_L"), keycode("Shift_R")}
        self.paste_modifiers = set()
        self.paste_shift_states = set()
        self.finish_manual_paste = None
        self.chord = self.supers | {self.alt}
        self.other_modifiers = {keycode(name) for name in
                                ("Alt_R", "Shift_L", "Shift_R", "Control_L", "Control_R",
                                 "ISO_Level3_Shift", "Meta_L", "Meta_R")} - self.chord - {0}
        self.worker_path = Path(os.environ.get("DESKTOP_DICTATION_WORKER",
                                               Path(__file__).with_name("transcribe.py")))
        self.paused_clients = {}
        self.navigation_guards = {}  # client -> last hold when navigation was observed
        self.overlay = Overlay(self.copy_recovery, self.paused_clients, self.resume_from_card)
        self.glow = RecordingGlow(self.x)
        self.history = DictationHistory()
        self.last_history_prune = 0.0
        self.priority_guard = ScopePauseGuard()
        self.priority_guard.install_cleanup_handlers()
        self.recording = None
        self.worker = None
        self.idle_since = time.monotonic()
        self.pending_backup = None
        self.paste_target = None
        self.expire_pending = None
        self.lock_generation = 0
        self.hold_serial = 0
        self.pending_read = None
        self.paste_serial = 0
        self.event_idle = None
        self.replay_deadline = 0
        self.selection = TextSelection(self.x)
        self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.clipboard_generation = 0
        self.x.xfixes_query_version()
        self.x.xfixes_select_selection_input(
            self.selection.window, self.selection.atom,
            xfixes.XFixesSetSelectionOwnerNotifyMask | xfixes.XFixesSelectionWindowDestroyNotifyMask
            | xfixes.XFixesSelectionClientCloseNotifyMask)
        self.locked = False
        saver = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
            "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", None)
        self.saver = saver
        saver.connect("g-signal", self.lock_changed)
        if saver.get_name_owner():
            self.locked, = saver.call_sync("GetActive", None, Gio.DBusCallFlags.NONE, 1000, None).unpack()
        self.held = False
        self.escape = self.x.keysym_to_keycode(XK.XK_Escape)
        # Accept either press order and lock-key variants.
        lock_masks = {0, X.LockMask}
        num = self.x.keysym_to_keycode(XK.XK_Num_Lock)
        for index, codes in enumerate(self.x.get_modifier_mapping()):
            if num in codes:
                lock_masks |= {mask | (1 << index) for mask in lock_masks}
        self.lock_masks = lock_masks
        self.resume_grabs = {}
        self.clients_atom = self.x.intern_atom("_NET_CLIENT_LIST")
        self.v_key = keycode("v")
        errors = []
        grabs = [(self.alt, X.Mod4Mask), *((code, X.Mod1Mask) for code in self.supers)]
        for code, modifier in grabs:
            for mask in lock_masks:
                self.root.grab_key(code, modifier | mask, False, X.GrabModeAsync, X.GrabModeAsync,
                                   onerror=lambda exc, _: errors.append(exc) or True)
        self.x.sync()
        if errors:
            raise RuntimeError("Super + Left Alt is already reserved")
        self.xi = self.x.query_extension("XInputExtension").major_opcode
        version = xinput.XIQueryVersion(display=self.x.display, opcode=self.xi, major_version=2, minor_version=1)
        if (version.major_version, version.minor_version) < (2, 1):
            raise RuntimeError("Desktop dictation needs XInput 2.1 for focus protection")
        GLib.io_add_watch(self.x.fileno(), GLib.IO_IN, self.events)
        self.keymap = Gdk.Keymap.get_for_display(Gdk.Display.get_default())
        self.keymap.connect("state-changed", self.modifiers_changed)
        GLib.timeout_add_seconds(5, self.maintenance)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.show_last)

    def show_last(self):
        if not self.locked and self.recording is None:
            active, _ = self.focus()
            window = GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(), active) if active else None
            self.overlay.present_at(window, animate=False)
            self.overlay.recall()
        return True

    def get_worker(self):
        if self.worker is None or self.worker.poll() is not None:
            if not self.worker_path.is_file():
                raise FileNotFoundError(self.worker_path)
            self.worker = subprocess.Popen(
                ["/usr/bin/python3", "-I", str(self.worker_path)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
        return self.worker

    def stop_worker(self):
        worker, self.worker = self.worker, None
        if worker and worker.poll() is None:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait()

    def lock_changed(self, proxy, sender, name, params):
        if name == "ActiveChanged":
            self.locked, = params.unpack()
            if self.locked:
                self.lock_generation += 1
                if self.recording:
                    self.end("Cancelled")
                self.interrupt_paste()
                self.release_resume_shortcuts()
                self.watch_window_changes()
                self.overlay.clear_recoveries()
                self.stop_worker()
            else:
                self.watch_guarded_windows()

    def watch_window_changes(self):
        guarded = not self.locked and not self.selection.guarded_reads.isdisjoint(self.navigation_guards)
        self.root.change_attributes(event_mask=X.PropertyChangeMask if self.paste_target or guarded else 0)

    def watch_input(self, mask):
        self.root.xinput_select_events([(xinput.AllMasterDevices, mask)])
        self.x.flush()

    def interrupt_paste(self):
        if self.expire_pending:
            self.expire_pending()
        else:
            self.retire_replay()

    def expire_overdue_paste(self):
        if self.paste_target is None or time.monotonic() < self.replay_deadline:
            return False
        self.interrupt_paste()
        return True

    def retire_replay(self):
        self.selection.replay = None
        if self.paste_target is not None:
            _, focus_id = self.paste_target
            self.paste_target = None
            self.watch_window_changes()
            self.x.create_resource_object("window", focus_id).change_attributes(
                event_mask=0, onerror=lambda exc, _: isinstance(exc, error.BadWindow))
            if self.recording is None:
                self.watch_input(0)
            self.x.flush()

    def focus(self):
        active = self.root.get_full_property(self.active_atom, X.AnyPropertyType)
        focused = self.x.get_input_focus().focus
        return (int(active.value[0]) if active and len(active.value) else 0,
                getattr(focused, "id", focused))

    def start(self):
        if self.locked:
            return
        if self.recording:
            self.overlay.reject_hold()
            return
        self.hold_serial += 1
        if not self.expire_pending or self.pending_read == "tagged":
            self.interrupt_paste()
        target = self.focus()
        active, _ = target
        window = GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(), active) if active else None
        self.overlay.present_at(window)
        try:
            self.watch_input(xinput.RawButtonPressMask | xinput.RawKeyPressMask | xinput.RawKeyReleaseMask)
            self.recording = Recording(self, target)
            recording = self.recording
            self.glow.track(window)
            GLib.timeout_add(90, lambda: self.recording is recording and self.tick())
        except OSError as exc:
            print(exc, file=sys.stderr)
            self.end("Could not start microphone or speech engine")

    def redirect_paste(self):
        # Navigation after an untagged payload already forbids further reads.
        # Keep that guard through the quiet interval even if focus moves away.
        if self.pending_read in ("navigation", "redirected"):
            self.pending_read = "redirected"
        else:
            self.interrupt_paste()

    def paste_key(self, event, code):
        # Only observed during the outstanding offer. Keep modifier state,
        # never the typed characters. The synthetic shortcut precedes dispatch.
        if event.evtype == xinput.RawKeyRelease:
            self.paste_modifiers.discard(code)
            return False
        if code in self.chord:
            self.paste_modifiers.add(code)
            return False
        if self.paste_modifiers == {self.alt} and self.x.keycode_to_keysym(code, 0) == XK.XK_Tab:
            self.redirect_paste()
        elif self.pending_read not in ("untagged", "typing", "navigation") or self.paste_modifiers & self.chord:
            self.interrupt_paste()
        elif code in self.controls | self.shifts:
            self.paste_modifiers.add(code)
            if self.pending_read != "navigation":
                self.pending_read = "typing"
        else:
            symbol = self.x.keycode_to_keysym(code, 0)
            control = bool(self.paste_modifiers & self.controls)
            shifted = bool(self.paste_modifiers & self.shifts)
            if symbol == XK.XK_v and control and shifted in self.paste_shift_states:
                return True
            printable = (0x20 <= symbol <= 0x7e or 0xa0 <= symbol <= 0xff
                         or 0x01000100 <= symbol <= 0x0110ffff)
            deletion = symbol in (XK.XK_BackSpace, XK.XK_Delete, XK.XK_KP_Delete) and not shifted
            if deletion or (printable and (not control or (symbol == XK.XK_a and not shifted))):
                if self.pending_read != "navigation":
                    self.pending_read = "typing"
            elif (XK.XK_Home <= symbol <= XK.XK_End
                  or symbol in (XK.XK_Tab, XK.XK_Return, XK.XK_KP_Enter, XK.XK_Escape)):
                # Navigation may redirect a native paste within the same X window.
                self.pending_read = "navigation"
                self.navigation_hold = self.hold_serial
            else:
                self.interrupt_paste()
        return False

    def events(self, *_):
        deferred_requests = []
        manual_paste = False
        grabbed_v = None
        offer_focus = self.paste_target[1] if self.expire_pending and self.paste_target else None
        batch_recipient = None
        if self.selection.replay:
            batch_recipient = self.selection.gestures[self.selection.replay[0]]
        remaining = self.x.pending_events()
        while remaining:
            remaining -= 1
            event = self.x.next_event()
            if (self.paste_target and self.selection.press_time is not None
                    and getattr(event, "extension", None) == self.xi):
                detail = struct.unpack_from("=I", event.data, 6)[0]
                if event.evtype in (xinput.RawKeyPress, xinput.RawKeyRelease):
                    if self.paste_key(event, detail):
                        # A queued read from this editor could predate the V.
                        # An identified clipboard manager reads independently.
                        if any(self.selection.could_be_recipient(req) for req in deferred_requests):
                            self.interrupt_paste()
                        else:
                            manual_paste = True
                elif event.evtype == xinput.RawButtonPress and detail == 1:
                    self.redirect_paste()
                elif event.evtype == xinput.RawButtonPress and detail not in (4, 5, 6, 7):
                    self.interrupt_paste()
            if self.paste_target and (
                    (event.type == X.FocusOut and event.mode == X.NotifyNormal
                     and event.window.id == self.paste_target[1])
                    or (event.type == X.PropertyNotify and event.atom == self.active_atom)):
                self.redirect_paste()
            if (event.type == X.PropertyNotify and event.window == self.root
                    and event.atom in (self.active_atom, self.clients_atom)):
                self.watch_guarded_windows(active_only=event.atom == self.active_atom)
            # These events and the final grab are ordered on the same connection.
            if isinstance(event, xfixes.SelectionNotify):
                empty_restore = (event.owner.id == X.NONE
                                 and event.sequence_number == self.selection.empty_restore_serial)
                if empty_restore:
                    self.selection.empty_restore_serial = None
                if event.owner.id not in (X.NONE, self.selection.window.id):
                    self.clipboard_generation += 1
                if (event.owner.id != self.selection.window.id and
                        self.x.get_selection_owner(self.selection.atom) != self.selection.window):
                    self.interrupt_paste()
                    self.selection.guarded_reads.clear()
                    # Restoring an originally empty clipboard relinquishes
                    # ownership as part of the same paste. A different owner
                    # taking over ends our reason to intercept manual V.
                    if not empty_restore:
                        self.release_resume_shortcuts()
                        self.watch_window_changes()
            elif event.type == X.SelectionRequest:
                if not deferred_requests:
                    # The focus round trip brings preceding input and focus
                    # events into this snapshot. Do it once per batch for
                    # first reads, replay and target negotiation alike.
                    if self.paste_target and self.focus() != self.paste_target:
                        self.redirect_paste()
                    remaining = self.x.pending_events()
                deferred_requests.append(event)
            elif event.type == X.SelectionClear:
                if self.x.get_selection_owner(self.selection.atom) != self.selection.window:
                    self.selection.text = ""
                    self.selection.saved = None
            elif (event.type == X.KeyPress and event.detail == self.v_key and not event.send_event
                  and event.window != self.root):
                if event.window.id in self.resume_grabs and event.window.id != offer_focus:
                    self.replay_resume_shortcut(event, deferred_requests)
                else:
                    # Chrome must see the ownership change before receiving V.
                    grabbed_v = event
            elif event.type == X.KeyPress and event.detail in self.chord:
                self.modifiers_changed()
            elif event.type == X.KeyRelease and event.detail in self.chord:
                self.check_release()
            elif self.recording:
                if event.type == X.KeyPress and event.detail == self.escape:
                    self.cancel()
                elif getattr(event, "extension", None) == self.xi and event.evtype == xinput.RawKeyPress:
                    # XI2 raw detail is a CARD32 at byte 16 of the wire event.
                    code = struct.unpack_from("=I", event.data, 6)[0]
                    if code == self.escape and self.held:
                        self.cancel()
        if manual_paste and self.finish_manual_paste:
            if self.pending_read == "redirected" or self.focus() != self.paste_target:
                self.interrupt_paste()
            elif not self.expire_overdue_paste():
                self.finish_manual_paste()
                batch_recipient = None
        if grabbed_v is not None:
            # Focus can leave the original window while the key is frozen.
            # Discard that press rather than replay it into another client.
            unresolved = self.expire_pending is not None
            if unresolved:
                self.interrupt_paste()
            mode = X.AsyncKeyboard
            self.x.grab_server()
            try:
                if not unresolved and not self.locked and self.x.get_input_focus().focus == grabbed_v.window:
                    mode = X.ReplayKeyboard
            finally:
                self.x.allow_events(mode, grabbed_v.time)
                self.x.ungrab_server()
                self.x.flush()
        if deferred_requests:
            # A cancellation can release an empty clipboard while draining.
            owns_selection = self.x.get_selection_owner(self.selection.atom) == self.selection.window
            if not owns_selection:
                self.interrupt_paste()
            for request in deferred_requests:
                client = self.selection.client_id(request.requestor.id)
                if owns_selection and request.selection == self.selection.atom:
                    # An old conversion arrived before a fresh dispatch. Keep
                    # the ordinary pause until the user explicitly resumes.
                    readers = self.selection.guarded_reads if client[0] != "process" else (client,)
                    for reader in readers:
                        if reader in self.selection.guarded_reads and reader in self.paused_clients:
                            if self.navigation_guards.pop(reader, None) is not None:
                                self.watch_window_changes()
                            if not self.locked:
                                self.overlay.late_read(reader, show=self.recording is None)
                if (request.selection == self.selection.atom
                        and self.pending_read in ("typing", "navigation", "redirected")
                        and (client == self.selection.recipient or client[0] != "process")):
                    # Typing could have moved the caret before a delayed
                    # conversion. Refuse it and its possible fallback reads.
                    self.interrupt_paste()
                # A busy event loop or an X server round trip can outlast the
                # timer. Check the absolute cutoff before each wire reply.
                if self.expire_overdue_paste():
                    owns_selection = self.x.get_selection_owner(self.selection.atom) == self.selection.window
                if not owns_selection:
                    self.selection.notify(request, X.NONE)
                elif batch_recipient is not None and self.paste_target is None:
                    # Even a previously acknowledged tagged offer may have
                    # ended in this batch. Never substitute its saved clipboard
                    # for a conversion queued against that offer.
                    self.selection.serve(request, client=client, interrupted_client=batch_recipient)
                else:
                    self.selection.serve(request, client=client)
        # Round trips can buffer more events in python-xlib without another
        # fd wakeup. Yield to GLib before taking a fresh finite snapshot.
        if self.x.pending_events() and self.event_idle is None:
            self.event_idle = GLib.idle_add(self.buffered_events)
        return True

    def buffered_events(self):
        self.event_idle = None
        self.events()
        return False

    def chord_down(self, keys=None):
        if keys is None:
            keys = self.x.query_keymap()
        def down(code):
            return keys[code // 8] & (1 << (code % 8))
        return down(self.alt) and any(down(code) for code in self.supers)

    def check_release(self, keys=None):
        if self.held and not self.chord_down(keys):
            self.held = False
            self.overlay.release_hold()
            if self.recording and self.recording.released is None:
                self.recording.release()
                self.overlay.finish()

    def maintenance(self):
        self.events()
        now = time.monotonic()
        if not self.recording and self.worker and now - self.idle_since >= 900:
            self.stop_worker()
        if now - self.last_history_prune >= 3600:
            self.last_history_prune = now
            try:
                self.history.prune()
            except OSError:
                pass
        return True

    def record_history(self, text, app="", outcome="pasted"):
        try:
            self.history.record(text, app=app, outcome=outcome)
        except OSError as error:
            print(f"Dictation history write failed: {error}", file=sys.stderr)

    def modifiers_changed(self, keymap=None):
        # GDK receives XKB modifier changes even during Mutter's Super grab.
        # Idle dictation therefore needs neither keystroke monitoring nor polling.
        keys = self.x.query_keymap()
        if keymap is not None and not self.held and self.expire_pending and self.chord_down(keys):
            # GDK can announce the chord before our X connection has processed
            # the Enter that preceded it. The keymap round trip buffered both.
            self.events()
            keys = self.x.query_keymap()
        if (not self.held and self.chord_down(keys) and
                not any(keys[c // 8] & (1 << (c % 8)) for c in self.other_modifiers)):
            self.held = True
            self.start()
        self.check_release(keys)

    def retarget(self, rec, target):
        rec.target = target
        rec.client = self.selection.client_id(target[0])
        try:
            window = self.x.create_resource_object("window", target[0])
            wm_class = window.get_wm_class() if target[0] else None
            rec.app_name = wm_class[-1] if wm_class else f"application {rec.client[1]}"
            rec.paste_keys = paste_shortcut(wm_class)
        except error.BadWindow:
            rec.app_name = f"application {rec.client[1]}"
            rec.paste_keys = ()
        return rec.client

    def tick(self):
        self.events()
        rec = self.recording
        if rec:
            current = self.focus()
            if current != rec.target:
                self.retarget(rec, current)
                if rec.released is None and not rec.unsafe:
                    active, _ = current
                    window = (GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(), active)
                              if active else None)
                    self.glow.track(window)
            if rec.unsafe and self.glow.target:
                self.glow.stop()
            elif self.glow.get_visible():
                self.glow.place()
            now = time.monotonic()
            if rec.released and now - rec.released > 30 + (rec.released - rec.started) / 2:
                self.failure("Speech engine timed out")
            elif not rec.released and now - rec.started > 300:
                rec.release()
                rec.unsafe = True
                self.overlay.finish()
                self.overlay.label.set_text("Five-minute limit · finishing…")
        return True

    def audio_level(self, rms):
        self.overlay.level(rms)
        rec = self.recording
        if rec.released is None and not rec.unsafe and self.glow.target:
            self.glow.level(self.overlay.levels[-1])

    def cancel(self):
        rec = self.recording
        rec.cancelled = True
        if not rec.released:
            rec.release()
        self.overlay.message("Cancelled", 550)

    def failure(self, message):
        if self.recording.cancelled:
            self.end("Cancelled")
        elif self.recording.last_partial:
            self.recover(self.recording.last_partial, incomplete=True)
        else:
            self.end(message)

    def engine_progress(self, text):
        if not self.recording.cancelled and not self.recording.last_partial:
            self.overlay.label.set_text(text)

    def partial(self, text):
        if not self.recording.cancelled and text.strip():
            self.recording.last_partial = text.strip()
            self.overlay.label.set_text(text.strip())

    def end(self, message=None):
        self.glow.stop()
        self.idle_since = time.monotonic()
        rec, self.recording = self.recording, None
        if rec:
            rec.close()
        if self.paste_target is None:
            self.watch_input(0)
        if message is not None:
            self.overlay.message(message, 2200)

    def keyboard_available(self):
        # Called under our server grab. No client can acquire a new keyboard
        # grab between this probe and the queued paste events.
        status = self.root.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime)
        if status != X.GrabSuccess:
            return False
        self.x.ungrab_keyboard(X.CurrentTime)
        return True

    def focus_inside(self, window_id, focus_id):
        if not window_id or focus_id in (X.NONE, X.PointerRoot):
            return False
        focused = self.x.create_resource_object("window", focus_id)
        try:
            for _ in range(32):
                if focused.id == window_id:
                    return True
                if focused == self.root:
                    break
                focused = focused.query_tree().parent
        except error.BadWindow:
            pass
        return False

    def hold_blocked(self, client):
        if client not in self.paused_clients:
            return False
        navigation_hold = self.navigation_guards.get(client)
        return navigation_hold is None or self.hold_serial <= navigation_hold

    def paste_blocked_reason(self, rec, modifiers):
        # Called after syncing inside the server grab, immediately before dispatch.
        if self.hold_blocked(rec.client):
            # The card shows the live pause state until the user resumes.
            return "Ready to copy"
        if rec.client[0] != "process":
            return "Couldn’t identify the app"
        if not rec.paste_keys:
            return "Use Copy in this app"
        if (rec.unsafe or rec.target != self.focus() or not self.focus_inside(*rec.target)
                or rec.client != self.selection.client_id(rec.target[0])
                or rec.client != self.selection.client_id(rec.target[1])):
            return "Focus or input changed"
        if (rec.clipboard_generation != self.clipboard_generation
                or rec.clipboard_owner != self.x.get_selection_owner(self.selection.atom)):
            return "Clipboard changed"
        if self.x.pending_events():
            return "Desktop changed during dictation"
        if modifiers not in self.lock_masks:
            return "Modifier key held"
        if not rec.backup or not rec.backup.ready:
            return "Couldn’t back up clipboard"
        if not self.keyboard_available():
            return "Keyboard in use"
        return None

    def recover(self, text, incomplete=False, reason=None):
        client = self.recording.client
        app_name = getattr(self.recording, "app_name", "")
        self.record_history(text, app=app_name, outcome="partial" if incomplete else "recovery")
        self.end()
        self.overlay.recover(text, incomplete, client, reason=reason)

    def copy_recovery(self, text):
        self.interrupt_paste()
        if self.paused_clients or self.selection.gestures:
            self.clipboard_generation += 1
            timestamp = GdkX11.x11_get_server_time(self.overlay.get_window())
            return self.selection.copy(text, timestamp, self.paused_clients)
        self.clipboard.set_text(text, -1)
        self.clipboard.store()
        Gdk.Display.get_default().flush()
        self.x.sync()
        return (
            self.x.get_selection_owner(self.selection.atom) != X.NONE
            and self.clipboard.wait_for_text() == text
        )

    def paste_keys_available(self, window, client, keys, v_masks, locks):
        # A passive grab can intercept any press, starting with bare Control.
        # Probe while the server is grabbed so no client can race dispatch.
        shortcuts = [(keys[0], lock) for lock in locks]
        if len(keys) == 3:
            shortcuts.extend((keys[1], X.ControlMask | lock) for lock in locks)
        shortcuts.extend((keys[-1], mask) for mask in v_masks)
        # X also activates grabs below focus when the grab window contains
        # the pointer. Start at that child and walk the whole path to root.
        child = window.query_pointer().child
        while child:
            window = child
            child = window.query_pointer().child
        caught = error.CatchError()
        while True:
            previous = self.resume_grabs.get(window.id)
            if previous and previous[0] != self.selection.client_id(window.id):
                # The XID has been reused since the guarded window closed.
                del self.resume_grabs[window.id]
                previous = None
            if previous and previous[0] != client:
                return False
            for key, mask in shortcuts:
                window.grab_key(key, mask, False, X.GrabModeAsync, X.GrabModeSync, onerror=caught)
                # A declined offer must leave the previous resume shortcut intact.
                # UngrabKey can only release this connection's reservations.
                if not (previous and key == self.v_key and mask in previous[2]):
                    window.ungrab_key(key, mask, onerror=caught)
            if window == self.root:
                break
            window = window.query_tree().parent
        self.x.sync()
        return caught.get_error() is None

    def watch_guarded_windows(self, active_only=False):
        clients = self.selection.guarded_reads.intersection(self.navigation_guards)
        self.watch_window_changes()
        if self.locked or not clients:
            return
        # Keep identities and ownership stable through passive-grab installation.
        self.x.grab_server()
        try:
            if self.x.get_selection_owner(self.selection.atom) != self.selection.window:
                return
            # The WM lists client windows even when it reparents them under frames.
            # Bare X servers have the top-level windows directly under the root.
            windows = {self.focus()[0]}
            if not active_only:
                listed = self.root.get_full_property(self.clients_atom, X.AnyPropertyType)
                windows.update(listed.value if listed else (w.id for w in self.root.query_tree().children))
            for xid in windows:
                if not xid or xid == self.root.id:
                    continue
                client = self.selection.client_id(xid)
                if client not in clients:
                    continue
                window = self.x.create_resource_object("window", xid)
                try:
                    if window.get_attributes().map_state != X.IsViewable:
                        continue
                    wm_class = window.get_wm_class() or ()
                except error.BadWindow:
                    continue
                keys = paste_shortcut(wm_class)
                if keys:
                    shifts = {XK.XK_Shift_L in keys}
                    if is_chrome(wm_class):
                        shifts.add(True)
                    self.watch_resume_shortcut(client, (xid, None), shifts)
        finally:
            self.x.ungrab_server()
            self.x.flush()

    def watch_resume_shortcut(self, client, target, shifts):
        window = self.x.create_resource_object("window", target[0])
        masks = {X.ControlMask | (X.ShiftMask if shift else 0) | lock
                 for shift in shifts for lock in self.lock_masks}
        requests = {mask: error.CatchError(error.BadAccess, error.BadWindow) for mask in masks}
        for mask, result in requests.items():
            window.grab_key(self.v_key, mask, False, X.GrabModeAsync, X.GrabModeSync,
                            onerror=result)
        self.x.sync()
        acquired = {mask for mask, result in requests.items() if result.get_error() is None}
        if acquired:
            self.resume_grabs[window.id] = client, target, acquired
        else:
            self.resume_grabs.pop(window.id, None)

    def replay_resume_shortcut(self, event, queued):
        # Replay the physical V to its native handler even if Resume raced
        # the frozen grab, or an older conversion prevents releasing the guard.
        resumed = None
        self.x.grab_server()
        try:
            grab = self.resume_grabs.get(event.window.id)
            if not grab or self.locked:
                return
            client, target, _ = grab
            active, focused = self.focus()
            if (active == target[0] and (target[1] is None or focused == target[1])
                    and self.focus_inside(active, focused)
                    and self.selection.client_id(focused) == client
                    and self.selection.client_id(active) == client
                    and not any(self.selection.could_be_recipient(req, client) for req in queued)):
                self.resume_client(client)
                resumed = client
        finally:
            self.x.allow_events(X.ReplayKeyboard, event.time)
            self.x.ungrab_server()
            self.x.flush()

        if resumed is not None:
            self.overlay.client_resumed(resumed)

    def release_resume_shortcuts(self, client=None):
        if not self.resume_grabs:
            return
        for xid, (owner, _, masks) in list(self.resume_grabs.items()):
            if client is None or owner == client:
                window = self.x.create_resource_object("window", xid)
                for mask in masks:
                    window.ungrab_key(self.v_key, mask, onerror=lambda exc, _: isinstance(exc, error.BadWindow))
                del self.resume_grabs[xid]
        self.x.flush()

    def resume_client(self, client):
        self.release_resume_shortcuts(client)
        self.navigation_guards.pop(client, None)
        self.paused_clients.pop(client, None)
        self.selection.guarded_reads.discard(client)
        self.watch_window_changes()

    def resume_from_card(self, client):
        selection = self.selection
        guarded = client in selection.guarded_reads
        self.resume_client(client)
        if not guarded or self.pending_backup is not None:
            return
        # GTK can cache a refused format query and disable its Paste action.
        # Notify it after Resume only while we still serve the same clipboard.
        timestamp = GdkX11.x11_get_server_time(self.overlay.get_window())
        self.x.grab_server()
        try:
            if self.x.get_selection_owner(selection.atom) == selection.window:
                selection.window.set_selection_owner(selection.atom, timestamp)
                selection.time = timestamp
        finally:
            self.x.ungrab_server()
            self.x.flush()

    def commit(self, text):
        if self.recording.cancelled:
            self.end("Cancelled")
            return
        if not text:
            self.end("No speech heard")
            return
        rec = self.recording
        client = rec.client
        if not rec.released:
            self.end("Speech engine stopped before release")
            return
        awaiting_modifier = (not rec.unsafe and time.monotonic() - rec.released < 2
                             and self.root.query_pointer().mask & (X.Mod1Mask | X.Mod4Mask))
        if self.pending_backup is not None or awaiting_modifier:
            if self.pending_backup is not None:
                self.overlay.status.set_text("Waiting for previous paste")
            def after_release():
                if self.recording is rec:
                    self.commit(text)
                return False
            GLib.timeout_add(10, after_release)
            return
        self.events()
        if self.recording is not rec:
            return
        timestamp = GdkX11.x11_get_server_time(self.overlay.get_window())
        # GTK can request fresh server time while handling the paste. Keep
        # that conversion distinct from one tagged with the directed event.
        time.sleep(.002)
        pasted = False
        serial = self.paste_serial + 1
        restored = False
        lock_generation = self.lock_generation
        hold_serial = self.hold_serial
        paste_grabs = []

        def restore(late_client=None, keep_replay=False):
            nonlocal restored
            restored = True
            self.expire_pending = None
            self.finish_manual_paste = None
            self.paste_modifiers.clear()
            self.pending_backup = None
            self.pending_read = None
            if not keep_replay:
                self.retire_replay()
            self.selection.put_back(rec.backup, late_client)
            for modifiers in paste_grabs:
                focus_window.ungrab_key(self.v_key, modifiers,
                                       onerror=lambda exc, _: isinstance(exc, error.BadWindow))
            self.x.flush()

        # A new hold permits one bounded offer. Guard the restored clipboard
        # again unless the user deliberately pastes or resumes.
        default_guard = object()

        def confirm(keep_replay=False, guard_hold=default_guard):
            target_client = rec.client
            if guard_hold is default_guard:
                guard_hold = hold_serial if target_client in self.navigation_guards else None
            late_client = target_client if guard_hold is not None else None
            delivered_exact = (
                self.selection.delivered_text == text
                and self.selection.delivered_recipient == target_client
            )
            verified_paste = (
                delivered_exact
                and late_client is None
                and target_client not in self.paused_clients
                and self.pending_read in ("tagged", "untagged", "typing")
                and self.focus() == rec.target
                and self.focus_inside(*rec.target)
            )
            restore(late_client=late_client, keep_replay=keep_replay and late_client is None)
            self.record_history(text, app=rec.app_name, outcome="pasted")
            if late_client is not None:
                self.paused_clients[target_client] = rec.app_name
                self.navigation_guards[target_client] = guard_hold
                if rec.backup.values:
                    self.watch_guarded_windows()
                else:
                    self.watch_resume_shortcut(target_client, rec.target, self.paste_shift_states)
            if self.lock_generation == lock_generation:
                self.overlay.recover_confirmed(
                    text, show=self.recording is None, client=late_client, auto_close=verified_paste
                )

        def interrupt():
            target_client = rec.client
            if self.pending_read == "tagged":
                # Empty backups can keep a delivered GTK offer alive for a
                # second conversion. A redirect ends that gesture successfully.
                confirm()
                return False
            navigated = self.pending_read in ("navigation", "redirected")
            unread_timeout = self.pending_read is None and time.monotonic() >= self.replay_deadline
            restore(target_client)
            self.record_history(text, app=rec.app_name, outcome="recovery")
            if navigated:
                self.watch_resume_shortcut(target_client, rec.target, self.paste_shift_states)
            # A conversion need not be the paste that changes the field.
            self.paused_clients[target_client] = rec.app_name
            if self.lock_generation == lock_generation:
                reason = "App didn’t read the paste" if unread_timeout else None
                self.overlay.recover(text, client=target_client, show=self.recording is None, reason=reason)
            return False

        def settle(deadline=False):
            nonlocal settle_timer
            if serial != self.paste_serial:
                return False
            if restored:
                if deadline:
                    self.retire_replay()
                return False
            if not deadline:
                settle_timer = None
            # A timer can run while raw input is buffered on the X connection.
            self.x.sync()
            self.events()
            self.expire_overdue_paste()
            if restored or (not deadline and settle_timer is not None):
                return False
            # An untagged recipient still negotiating at the hard deadline
            # could otherwise paste the restored clipboard on its next read.
            if (self.pending_read is None or (self.focus() != rec.target and self.pending_read != "redirected")
                    or self.x.get_selection_owner(self.selection.atom) != self.selection.window
                    or (deadline and self.pending_read != "tagged")):
                return interrupt()
            if self.pending_read in ("navigation", "redirected"):
                confirm(guard_hold=self.navigation_hold)
                return False
            confirm(keep_replay=(self.pending_read != "typing" and bool(rec.backup.values)
                                 and not deadline and hold_serial == self.hold_serial))
            return False

        settle_timer = None
        def on_read(untagged):
            nonlocal settle_timer
            self.pending_read = "untagged" if untagged else "tagged"
            if untagged:
                # Clients may negotiate several formats in one native paste.
                # Serialize subsequent holds until their reads have settled.
                if settle_timer is not None:
                    GLib.source_remove(settle_timer)
                settle_timer = GLib.timeout_add(350, settle)
                return
            # With an empty backup, dropping ownership now would also drop
            # a second conversion from the same GTK paste handler. Keep the
            # empty selection available until the delivery window closes.
            if rec.backup.values:
                GLib.idle_add(settle)
            else:
                self.selection.saved = {}
        reason = None
        self.x.grab_server()
        try:
            self.x.sync()
            client = self.retarget(rec, self.focus())
            modifiers = self.root.query_pointer().mask & 0xff
            reason = self.paste_blocked_reason(rec, modifiers)
            if reason is None:
                window = self.x.create_resource_object("window", rec.target[0])
                keys = [self.x.keysym_to_keycode(sym) for sym in rec.paste_keys]
                wm_class = window.get_wm_class() or ()
                chrome = is_chrome(wm_class)
                focus_window = self.x.create_resource_object("window", rec.target[1])
                shift_states = {XK.XK_Shift_L in rec.paste_keys}
                if chrome:  # Chrome also accepts Ctrl+Shift+V for plain-text paste.
                    shift_states.add(True)
                # Chrome also reserves future manual V presses, which may use a different lock state.
                locks = self.lock_masks if chrome else (modifiers,)
                v_masks = [X.ControlMask | (X.ShiftMask if shift else 0) | lock
                           for shift in shift_states for lock in locks]
                if paste_shortcut(wm_class) != rec.paste_keys or not all(keys):
                    reason = "Paste shortcut changed"
                elif not self.paste_keys_available(focus_window, client, keys, v_masks, locks):
                    reason = "Paste shortcut in use"
                elif self.selection.claim(text, timestamp, client, rec.backup, on_read):
                    if chrome:
                        paste_grabs = v_masks
                    if client in self.navigation_guards:
                        self.resume_client(client)
                    self.pending_read = None
                    self.paste_modifiers.clear()
                    self.paste_shift_states = shift_states
                    self.finish_manual_paste = lambda: confirm(guard_hold=None)
                    self.expire_pending = interrupt
                    self.paste_target = rec.target
                    self.watch_window_changes()
                    focus_window.change_attributes(event_mask=X.FocusChangeMask)
                    self.pending_backup = rec.backup
                    self.paste_serial = serial
                    self.selection.dispatch(timestamp)
                    self.replay_deadline = time.monotonic() + PASTE_TIMEOUT_MS / 1000
                    # Deliver V with its modifier state directly to the editor's
                    # X connection without changing the keyboard's global state.
                    state = X.ControlMask | (X.ShiftMask if XK.XK_Shift_L in rec.paste_keys else 0)
                    for event_type in (KeyPress, KeyRelease):
                        focus_window.send_event(event_type(
                            time=timestamp, root=self.root, window=focus_window, child=X.NONE,
                            root_x=0, root_y=0, event_x=0, event_y=0, state=state,
                            detail=keys[-1], same_screen=True), event_mask=0, propagate=False)
                    # Hold the next manual V until Chrome sees the restored clipboard.
                    for mask in paste_grabs:
                        focus_window.grab_key(self.v_key, mask, False, X.GrabModeAsync, X.GrabModeSync)
                    pasted = True
        except error.XError:
            pass
        finally:
            self.x.ungrab_server()
            self.x.flush()
        if pasted:
            self.end()
            self.overlay.message(text, duration=None, status="Waiting for app")
            remaining_ms = int((self.replay_deadline - time.monotonic()) * 1000) + 1
            GLib.timeout_add(max(1, remaining_ms), settle, True)
            self.events()
        else:
            self.recover(text, reason=reason)


if __name__ == "__main__":
    if os.environ.get("XDG_SESSION_TYPE", "x11") != "x11":
        sys.exit("Desktop dictation requires an X11 session")
    app = Dictation()
    if not app.locked:
        GLib.idle_add(lambda: (app.get_worker(), False)[1])
    try:
        Gtk.main()
    finally:
        if app.recording:
            app.recording.close()
        app.priority_guard.resume()
        app.stop_worker()
        app.x.close()
