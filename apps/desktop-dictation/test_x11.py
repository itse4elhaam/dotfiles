#!/usr/bin/python3
"""Exercise desktop dictation on a private Xvfb with GTK or optional Chrome."""
from itertools import product
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import time


def executable(path, source):
    path.write_text("#!/usr/bin/python3\n" + source)
    path.chmod(0o700)


def exercise(directory, real, other):
    os.environ.update(XDG_SESSION_TYPE="x11", GDK_BACKEND="x11", NO_AT_BRIDGE="1")
    os.environ["PATH"] = str(directory) + os.pathsep + os.environ["PATH"]
    audio = directory / "fixture.pcm"
    if real:
        # Exercise the worker with an empty home and just its own runtime and models.
        installed = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "desktop-dictation"
        t3_models = Path.home() / ".t3/userdata/speech/models"
        model_source = installed / "models"
        if not (model_source / "parakeet-unified-en-0.6b-Q8_0.gguf").is_file() and t3_models.is_dir():
            model_source = t3_models
        fixture_home = directory / "home"
        data_home = fixture_home / ".local/share"
        app_data = data_home / "desktop-dictation"
        app_data.mkdir(parents=True)
        (app_data / "models").symlink_to(model_source)
        for asset in installed.glob("engine-*"):
            (app_data / asset.name).symlink_to(asset)
        os.environ.update(HOME=str(fixture_home), XDG_DATA_HOME=str(data_home),
                          XDG_CONFIG_HOME=str(fixture_home / ".config"))
        os.environ.pop("DESKTOP_DICTATION_WORKER", None)
        samples = Path("/usr/share/sounds/alsa")
        subprocess.run(["sox", samples / "Front_Center.wav", samples / "Front_Left.wav",
                        samples / "Front_Center.wav", "-r", "16000", "-c", "1", "-b", "16",
                        "-e", "signed", "-t", "raw", audio], check=True)
    else:
        audio.write_bytes(b"\x00\x12" * 16000)
        worker = directory / "recognizer"
        executable(worker, """
import json, sys, time, os
from pathlib import Path
for line in sys.stdin.buffer:
    if line == b":finish\\n":
        time.sleep(.25)
        fixture = Path(os.environ["DICTATION_FIXTURE"]).with_suffix(".txt")
        print(json.dumps({"type":"final", "text":fixture.read_text() if fixture.exists() else "Finished words."}), flush=True)
    elif line != b":start\\n":
        print(json.dumps({"type":"partial", "text":"Live words"}), flush=True)
""")
        os.environ["DESKTOP_DICTATION_WORKER"] = str(worker)
    os.environ["DICTATION_FIXTURE"] = str(audio)
    executable(directory / "parec", """
import os, sys, time
with open(os.environ["DICTATION_FIXTURE"], "rb") as audio:
    while True:
        sys.stdout.buffer.write(audio.read(1280) or bytes(1280))
        sys.stdout.flush()
        time.sleep(.04)
""")
    from dictate import Dictation, Gdk, Gtk, paste_shortcut
    from Xlib import X, XK, Xatom, display, error
    from gi.repository import GLib
    x = display.Display()
    window, box = Gtk.Window(), Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    first, second = Gtk.Entry(), Gtk.Entry()
    box.add(first)
    box.add(second)
    window.add(box)
    window.show_all()
    first.grab_focus()
    Gdk.Display.get_default().sync()
    xid = window.get_window().get_xid()
    x.screen().root.change_property(x.intern_atom("_NET_ACTIVE_WINDOW"), Xatom.WINDOW, 32, [xid])
    x.create_resource_object("window", xid).set_input_focus(X.RevertToParent, X.CurrentTime)
    x.sync()
    app = Dictation()

    def until(test, timeout=4):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            if test():
                return
            time.sleep(.005)
        raise AssertionError(f"Timed out, overlay reads {app.overlay.label.get_text()!r}")

    def keys(*sequence):
        subprocess.run(["xdotool", *sequence], check=True)

    def hold(a, b):
        keys("keydown", a, "keydown", b)
        until(lambda: app.recording is not None)
        until(lambda: bool(app.recording.last_partial), 15)
        assert max(app.overlay.levels) > 0

    app.clipboard.set_text("Original text", -1)
    until(lambda: app.clipboard_generation > 0)
    paste_events = []
    paste_handler = first.connect("paste-clipboard", lambda entry: paste_events.append(
        bool(Gtk.get_current_event().send_event)))
    start = time.monotonic()
    hold("Super_L", "Alt_L")
    until(app.glow.get_mapped)
    run = app.overlay.label.get_layout().get_iter().get_run_readonly()
    assert app.overlay.wave.get_visible()
    assert run.item.analysis.font.describe().get_family() == "Inter"
    from Xlib.ext import shape
    def check_outline(glow):
        Gdk.Display.get_default().sync()
        light = x.create_resource_object("window", glow.get_window().get_xid())
        assert not light.shape_get_rectangles(shape.SK.Input).rectangles
        _, _, width, height, _ = glow.bounds
        scale = glow.get_scale_factor()
        cx, cy = width * scale // 2, height * scale // 2
        rim = light.shape_get_rectangles(shape.SK.Bounding).rectangles
        assert rim and not any(r.x <= cx < r.x + r.width and r.y <= cy < r.y + r.height
                               for r in rim), (glow.bounds, rim)
    check_outline(app.glow)
    assert app.focus() == app.recording.target
    if not real:
        window.move(40, 35)
        window.resize(320, 140)
        until(lambda: app.glow.bounds[:4] == (40, 35, 320, 140))
        assert app.focus() == app.recording.target
    print(f"First partial at {time.monotonic() - start:.2f}s: {app.overlay.label.get_text()}", flush=True)
    keys("click", "4")
    release = time.monotonic()
    keys("keyup", "Super_L")
    until(lambda: app.recording.released is not None)
    assert not app.glow.get_visible()
    assert not first.get_text()
    keys("keyup", "Alt_L")
    until(lambda: bool(first.get_text()), 12)
    text = first.get_text()
    print(f"Inserted after {time.monotonic() - release:.2f}s: {text}", flush=True)
    until(lambda: app.selection.saved is not None)
    assert app.clipboard.wait_for_text() == "Original text"
    first.disconnect(paste_handler)
    assert paste_events == [True], "Expected a single window-addressed paste"
    assert app.overlay.recovery == text
    assert not app.overlay.wave.get_visible()
    assert app.overlay.label.get_ellipsize().value_nick == "end"
    app.overlay.dismiss_recovery()
    if real:
        assert "front" in text.lower()
        # A short second utterance can end before the first native partial.
        second.grab_focus()
        keys("keydown", "Alt_L", "keydown", "Super_L")
        until(lambda: app.recording is not None)
        until(lambda: time.monotonic() - app.recording.started > 1.35)
        release = time.monotonic()
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(second.get_text()), 12)
        print(f"Short hold inserted after {time.monotonic() - release:.2f}s: {second.get_text()}", flush=True)
        assert "front" in second.get_text().lower()
        if "--chrome" not in sys.argv:
            app.stop_worker()
            return
    else:
        assert text == "Finished words."
    assert paste_shortcut(("gnome-terminal-server", "Gnome-terminal")) == (XK.XK_Control_L, XK.XK_Shift_L, XK.XK_v)
    if "--chrome" in sys.argv or "--chrome-grabs" in sys.argv:
        page = directory / "editor.html"
        page.write_text("""<meta charset="utf-8"><title>Dictation fixture</title>
            <input id="first" autofocus><textarea id="second"></textarea>
            <div id="editor" contenteditable></div><div id="next" contenteditable></div><input id="chat">
            <script>
            function ready() {
              if (document.hasFocus() && document.activeElement.id === "first")
                document.title = "Dictation fixture ready";
              else requestAnimationFrame(ready);
            }
            ready();
            const edits = [];
            document.addEventListener("focusin", event => {
              if (edits.length) document.title = JSON.stringify(edits) + " focus=" + event.target.id;
            });
            let plainPasteStarted = false;
            document.onkeydown = event => {
              if (event.target.id === "chat" && event.key === "Enter" && event.isTrusted) {
                event.preventDefault();
                edits.push(["chat", "submit", event.target.value]);
                event.target.value = "";
                document.title = JSON.stringify(edits);
              }
              if (event.target.id === "editor" && event.ctrlKey && event.shiftKey && event.code === "KeyV") {
                plainPasteStarted = true;
                document.title = "Manual paste key delivered";
              }
            };
            document.oninput = event => {
              if (!event.isTrusted) throw Error("Expected native input");
              const field = event.target;
              edits.push([field.id, event.inputType, field.value ?? field.textContent]);
              document.title = JSON.stringify(edits);
              if (field.id === "editor" && event.inputType === "deleteContentForward") {
                plainPasteStarted = false;
                setTimeout(() => {
                  if (!plainPasteStarted) document.title = "Deletion processed";
                }, 50);
              }
              if (field.id === "first" || field.id === "second") field.nextElementSibling.focus();
            };
            </script>""")
        chrome_env = dict(os.environ, DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(directory / "no-session-bus"),
                          GTK_USE_PORTAL="0")
        chrome_log = directory / "chrome.log"
        with chrome_log.open("wb") as log:
            chrome = subprocess.Popen(["google-chrome", "--ozone-platform=x11", "--enable-logging=stderr",
                "--user-data-dir=" + str(directory / "chrome-profile"), "--no-first-run",
                "--no-default-browser-check", "--disable-background-networking", "--disable-sync",
                "--disable-extensions", "--disable-gpu", "--password-store=basic",
                page.as_uri()], env=chrome_env, stdout=subprocess.DEVNULL, stderr=log)
        try:
            def field():
                return subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "Dictation fixture"],
                                      capture_output=True, text=True).stdout.strip()
            until(field, 20)
            browser = x.create_resource_object("window", int(field().splitlines()[0]))
            x.screen().root.change_property(app.active_atom, Xatom.WINDOW, 32, [browser.id])
            # Model a reparenting WM so the focus path includes an intermediate frame.
            if not real:
                frame = x.screen().root.create_window(0, 0, 960, 640, 0, X.CopyFromParent)
                frame.map()
                browser.reparent(frame, 0, 0)
            browser.set_input_focus(X.RevertToParent, X.CurrentTime)
            x.sync()
            def title(target=None):
                # Read the fixture's edit log in one X request as Chrome updates it.
                prop = (target or browser).get_full_property(x.intern_atom("_NET_WM_NAME"), X.AnyPropertyType,
                                                                sizehint=1024)
                return prop.value.decode() if prop else ""
            until(lambda: title().startswith("Dictation fixture ready"))
            if not real:
                # Exercise each dispatch policy against independent passive grabs.
                generation = app.clipboard_generation
                app.clipboard.set_text("Original text", -1)
                until(lambda: app.clipboard_generation > generation)
                focus = x.get_input_focus().focus
                masks = {X.ControlMask | shift | lock for shift in (0, X.ShiftMask)
                         for lock in app.lock_masks}
                probe = display.Display()
                child = focus.create_window(10, 10, 8, 8, 0, 0, X.InputOnly, X.CopyFromParent)
                child.map()
                child.warp_pointer(4, 4)
                browser_class = browser.get_wm_class()
                terminal_class = ("gnome-terminal-server", "Gnome-terminal")
                ctrl_shift = X.ControlMask | X.ShiftMask
                cases = (
                    (browser_class, x.screen().root, "v", X.ControlMask, "ctrl+v"),
                    (browser_class, frame, "v", ctrl_shift, "ctrl+shift+v"),
                    (browser_class, focus, "v", X.ControlMask, "ctrl+v"),
                    (browser_class, focus, "v", ctrl_shift, "ctrl+shift+v"),
                    (("fixture", "Fixture"), child, "v", X.ControlMask, "ctrl+v"),
                    (("fixture", "Fixture"), frame, "Control_L", 0, "Control_L"),
                    (terminal_class, frame, "Shift_L", X.ControlMask, "ctrl+Shift_L"),
                    (terminal_class, focus, "v", ctrl_shift, "ctrl+shift+v"),
                )
                try:
                    for wm_class, grab_window, name, occupied, shortcut in cases:
                        browser.set_wm_class(*wm_class)
                        code = x.keysym_to_keycode(XK.string_to_keysym(name))
                        probe_window = probe.create_resource_object("window", grab_window.id)
                        grab_window.grab_key(code, occupied, False, X.GrabModeAsync, X.GrabModeAsync)
                        x.sync()
                        serial = app.paste_serial
                        owner = x.get_selection_owner(app.selection.atom)
                        audio.with_suffix(".txt").write_text("Shortcut conflict")
                        hold("Super_L", "Alt_L")
                        keys("keyup", "Alt_L", "keyup", "Super_L")
                        until(lambda: app.recording is None)
                        assert app.paste_serial == serial, f"Dispatched despite occupied {shortcut}"
                        assert app.overlay.status.get_text() == "Paste shortcut in use"
                        assert app.overlay.recovery == "Shortcut conflict" and app.overlay.copy_button.get_visible()
                        assert title().startswith("Dictation fixture ready") and x.get_input_focus().focus == focus
                        assert x.get_selection_owner(app.selection.atom) == owner
                        assert app.clipboard.wait_for_text() == "Original text"
                        # The competitor keeps its grab. Every other combination
                        # must be free, including any partial dictation reservations.
                        for mask in masks | {occupied}:
                            caught = error.CatchError()
                            probe_window.grab_key(code, mask, False, X.GrabModeAsync,
                                                  X.GrabModeAsync, onerror=caught)
                            probe.sync()
                            if mask == occupied:
                                assert isinstance(caught.get_error(), error.BadAccess)
                            else:
                                assert caught.get_error() is None
                                probe_window.ungrab_key(code, mask)
                        probe.sync()
                        events = [x.next_event() for _ in range(x.pending_events())]
                        assert all(event.type != X.KeyPress or event.detail != code for event in events)
                        keys("key", shortcut)
                        x.sync()
                        events = [x.next_event() for _ in range(x.pending_events())]
                        assert any(event.type == X.KeyPress and event.detail == code
                                   and event.window == grab_window for event in events)
                        grab_window.ungrab_key(code, occupied)
                        x.sync()
                        app.overlay.dismiss_recovery()
                finally:
                    child.destroy()
                    browser.set_wm_class(*browser_class)
                    x.sync()
                    probe.close()
            expected = []
            for name, direction in (("first", "Center"), ("second", "Left"), ("editor", "Right"), ("next", "Center")):
                serial = app.paste_serial
                sentence = f"One complete sentence for {name}."
                if real:
                    subprocess.run(["sox", samples / f"Front_{direction}.wav", "-r", "16000", "-c", "1",
                                    "-b", "16", "-e", "signed", "-t", "raw", audio], check=True)
                else:
                    audio.with_suffix(".txt").write_text(sentence)
                hold("Super_L", "Alt_L")
                if real:
                    until(lambda: time.monotonic() - app.recording.started >= 2)
                keys("keyup", "Alt_L", "keyup", "Super_L")
                until(lambda: app.recording is None, 12)
                if real and name in ("editor", "next"):
                    # The confirmation card appears only after negotiation.
                    # Read the released transcript while the guard is active.
                    sentence = app.overlay.label.get_text()
                    assert direction.lower() in sentence.lower()
                elif real:
                    until(lambda: app.overlay.recovery and direction.lower() in app.overlay.recovery.lower())
                    sentence = app.overlay.recovery
                expected.append([name, "insertFromPaste", sentence])
                def correct_edits():
                    current = title()
                    return current.startswith("[") and json.JSONDecoder().raw_decode(current)[0] == expected
                try:
                    until(correct_edits)
                except AssertionError as exc:
                    raise AssertionError(
                        f"{name} expected {expected!r}, browser title {title()!r}, "
                        f"status {app.overlay.status.get_text()!r}, "
                        f"paste serial {serial} → {app.paste_serial}") from exc
                assert app.paste_serial == serial + 1
                assert app.clipboard.wait_for_text() == "Original text"
                print(name, "native paste", sentence, flush=True)
                if "--chrome-grabs" in sys.argv:
                    return
                if name == "editor":
                    assert app.pending_read == "untagged"
                    keys("key", "BackSpace", "ctrl+a", "Delete", "ctrl+shift+v")
                    # Keep the service busy while the renderer processes Delete.
                    # Chrome must still be waiting for the manual V. If Chrome
                    # starts that paste first, it can reuse the dictation even
                    # when every X11 text conversion returns the old clipboard.
                    deadline = time.monotonic() + 2
                    while time.monotonic() < deadline:
                        marker = title()
                        if marker.startswith(("Deletion processed", "Manual paste key delivered")):
                            break
                        time.sleep(.005)
                    assert marker.startswith("Deletion processed"), marker
                    expected.extend([
                        [name, "deleteContentBackward", sentence[:-1]],
                        [name, "deleteContentForward", ""],
                        [name, "insertFromPaste", "Original text"],
                    ])
                    try:
                        until(correct_edits)
                    except AssertionError as exc:
                        raise AssertionError(f"Editing and plain-text paste: {title()!r}") from exc
                    assert not app.paused_clients
                    keys("key", "Tab")
                    until(lambda: " focus=next" in title())
            assert app.pending_read == "untagged"
            keys("key", "x")
            until(lambda: app.pending_read == "typing")
            expected.append(["next", "insertText", sentence + "x"])
            keys("key", "Left", "ctrl+a", "ctrl+v")
            expected.append(["next", "insertFromPaste", "Original text"])
            until(correct_edits)
            assert not app.paused_clients
            # Tab within the page after a confirmed DOM insertion. Chrome
            # receives all navigation keys, then a user paste after quiet.
            keys("key", "ctrl+a", "Delete")
            expected.append(["next", "deleteContentForward", ""])
            until(correct_edits)
            hold("Alt_L", "Super_L")
            if real:
                until(lambda: time.monotonic() - app.recording.started >= 2)
            keys("keyup", "Super_L", "keyup", "Alt_L")
            until(lambda: app.recording is None, 12)
            sentence = app.overlay.label.get_text() if real else sentence
            expected.append(["next", "insertFromPaste", sentence])
            until(correct_edits)
            assert app.pending_read == "untagged"
            keys("key", "Return", "Left", "Right", "Up", "Down", "Home", "End",
                 "Prior", "Next", "Escape", "shift+Tab")
            expected.append(["next", "insertParagraph", sentence])
            until(lambda: app.pending_backup is None)
            keys("key", "ctrl+a", "ctrl+v")
            expected.append(["editor", "insertFromPaste", "Original text"])
            try:
                until(correct_edits)
            except AssertionError as exc:
                raise AssertionError(f"Navigation and user paste: {title()!r}") from exc
            assert not app.paused_clients
            until(lambda: app.pending_backup is None)
            assert app.clipboard.wait_for_text() == "Original text"
            keys("key", "Tab", "Tab")
            until(lambda: " focus=chat" in title())
            for number in range(3):
                sentence = f"Chat message {number + 1}."
                audio.with_suffix(".txt").write_text(sentence)
                if number == 1 and not real:
                    until(lambda: app.recording is not None and bool(app.recording.last_partial))
                    # A hold begun before quiet inherits the outstanding backup.
                    assert app.recording.backup is previous_backup, (
                        app.pending_read, app.navigation_guards, app.paused_clients, app.recording.unsafe)
                else:
                    hold("Super_L", "Alt_L")
                if real:
                    until(lambda: time.monotonic() - app.recording.started >= 2)
                keys("keyup", "Alt_L", "keyup", "Super_L")
                until(lambda: app.recording is None, 12)
                if real:
                    sentence = app.overlay.label.get_text()
                expected.append(["chat", "insertFromPaste", sentence])
                try:
                    until(correct_edits)
                except AssertionError as exc:
                    raise AssertionError((number, title(), app.overlay.status.get_text(), app.navigation_guards,
                                          app.paused_clients, app.hold_serial, app.overlay.pending)) from exc
                assert app.pending_read == "untagged" and app.focus()[0] == browser.id
                if number < 2:
                    previous_backup = app.pending_backup
                    assert previous_backup is not None
                    if number == 0 and not real:
                        keys("key", "Return", "keydown", "Super_L", "keydown", "Alt_L")
                    else:
                        keys("key", "Return")
                    expected.append(["chat", "submit", sentence])
                    until(correct_edits)
                    if number == 1:
                        until(lambda: bool(app.navigation_guards))
            until(lambda: app.pending_backup is None)
            assert app.navigation_guards and app.clipboard.wait_for_text() == "Original text"
            print("Chrome chat submitted twice and inserted three successive messages", flush=True)
            other_page = directory / "chat-window.html"
            other_page.write_text("""<title>Second chat fixture</title><input autofocus>
                <script>
                const edits = [];
                function log(type, event) {
                    if (event.target !== document.activeElement) throw Error("Expected focused input");
                    edits.push([type, event.target.value, event.isTrusted]);
                    document.title = JSON.stringify(edits);
                    console.log("second-chat " + document.title);
                }
                document.oninput = event => log(event.inputType, event);
                document.onkeydown = event => {
                    if (event.key === "Enter") {
                        log("submit", event);
                        event.target.value = "";
                        event.preventDefault();
                    }
                };
                </script>""")
            subprocess.run(["google-chrome", "--user-data-dir=" + str(directory / "chrome-profile"),
                            "--new-window", other_page.as_uri()], env=chrome_env, timeout=10,
                           check=True, capture_output=True)
            def other_chat():
                return subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "Second chat fixture"],
                                      capture_output=True, text=True).stdout.strip()
            until(other_chat)
            first_browser = browser
            browser = x.create_resource_object("window", int(other_chat().splitlines()[0]))
            second_browser = browser
            def activate(target):
                target.configure(stack_mode=X.Above)
                x.screen().root.change_property(app.active_atom, Xatom.WINDOW, 32, [target.id])
                target.set_input_focus(X.RevertToParent, X.CurrentTime)
                x.sync()
            activate(browser)
            until(lambda: browser.id in app.resume_grabs)
            hold("Super_L", "Alt_L")
            assert app.recording.client in app.navigation_guards and app.recording.target[0] == browser.id
            if real:
                until(lambda: time.monotonic() - app.recording.started >= 2)
            keys("keyup", "Alt_L", "keyup", "Super_L")
            until(lambda: app.recording is None, 12)
            sentence = app.overlay.label.get_text() if real else sentence
            second_edits = [["insertFromPaste", sentence, True]]
            # Chrome can throttle native window title updates beyond 350 ms.
            # Observe the renderer directly before issuing the next X event.
            def renderer_logged():
                marker = "second-chat " + json.dumps(second_edits, ensure_ascii=False, separators=(",", ":"))
                return marker in chrome_log.read_text(errors="replace")
            until(renderer_logged)
            print("A fresh hold inserted into another Chrome window", flush=True)
            if not real:
                # Return immediately to the already-open chat after submitting.
                # Keep the same two Chrome windows and process throughout.
                keys("key", "Return")
                second_edits.append(["submit", sentence, True])
                until(renderer_logged)
                assert app.pending_read in ("untagged", "navigation"), app.overlay.status.get_text()
                browser = first_browser
                activate(browser)
                audio.with_suffix(".txt").write_text("Fresh message.")
                serial = app.paste_serial
                hold("Super_L", "Alt_L")
                keys("keyup", "Alt_L", "keyup", "Super_L")
                until(lambda: app.recording is None and app.pending_backup is None)
                assert app.paste_serial == serial + 1, app.overlay.status.get_text()
                expected.append(["chat", "insertFromPaste", sentence + "Fresh message."])
                until(correct_edits)
                assert app.overlay.status.get_text().startswith("Sent to app")
                assert json.JSONDecoder().raw_decode(title(second_browser))[0] == second_edits
                print("Immediate Chrome window switch after Enter inserted exactly once", flush=True)
                # The last delivery was in A. A manual paste back in B must
                # still resume its normal clipboard, even after a declined offer.
                browser = second_browser
                activate(browser)
                # A new hold probes Chrome's shortcuts before claiming the
                # selection. A declined claim must preserve the older guard's
                # manual Ctrl+V, even when both use this same window.
                from unittest.mock import patch
                serial = app.paste_serial
                with patch("selection.MAX_GESTURES", 0):
                    hold("Super_L", "Alt_L")
                    keys("keyup", "Alt_L", "keyup", "Super_L")
                    until(lambda: app.recording is None)
                assert app.paste_serial == serial and app.overlay.copy_button.get_visible()
                keys("key", "ctrl+a", "ctrl+v")
                second_edits.append(["insertFromPaste", "Original text", True])
                until(renderer_logged)
                assert not app.paused_clients
                audio.with_suffix(".txt").write_text("After manual paste.")
                keys("key", "ctrl+a")
                hold("Super_L", "Alt_L")
                keys("keyup", "Alt_L", "keyup", "Super_L")
                second_edits.append(["insertFromPaste", "After manual paste.", True])
                until(renderer_logged)
                keys("key", "Return")
                second_edits.append(["submit", "After manual paste.", True])
                until(renderer_logged)
                until(lambda: bool(app.navigation_guards) and app.pending_backup is None)
                app.lock_changed(None, None, "ActiveChanged", GLib.Variant("(b)", (True,)))
                assert not app.resume_grabs and not app.overlay.get_visible()
                app.lock_changed(None, None, "ActiveChanged", GLib.Variant("(b)", (False,)))
                keys("key", "ctrl+v")
                second_edits.append(["insertFromPaste", "Original text", True])
                until(renderer_logged)
                assert not app.paused_clients
                keys("key", "ctrl+a")
                audio.with_suffix(".txt").write_text("After unlock.")
                hold("Super_L", "Alt_L")
                keys("keyup", "Alt_L", "keyup", "Super_L")
                second_edits.append(["insertFromPaste", "After unlock.", True])
                until(renderer_logged)
                print("Manual paste and fresh dictation succeeded in an earlier window and after unlock", flush=True)
            until(lambda: app.pending_backup is None)
            assert app.clipboard.wait_for_text() == "Original text"
        finally:
            chrome.terminate()
            # Chrome can request CLIPBOARD while shutting down. Keep serving X.
            try:
                until(lambda: chrome.poll() is not None, 10)
            finally:
                if chrome.poll() is None:
                    chrome.kill()
                    chrome.wait()
            app.stop_worker()
        return
    # A Caps Lock-only shortcut is a conflict only while that lock is active.
    root = x.screen().root
    assert not (root.query_pointer().mask & X.LockMask)
    root.grab_key(app.v_key, X.ControlMask | X.LockMask, False, X.GrabModeAsync, X.GrabModeAsync)
    x.sync()
    try:
        for caps_on in (False, True):
            if caps_on:
                keys("key", "Caps_Lock")
            generation = app.clipboard_generation
            app.clipboard.set_text("Original text", -1)
            until(lambda: app.clipboard_generation > generation)
            first.set_text("")
            serial = app.paste_serial
            owner = x.get_selection_owner(app.selection.atom)
            hold("Super_L", "Alt_L")
            keys("keyup", "Alt_L", "keyup", "Super_L")
            until(lambda: app.recording is None)
            if caps_on:
                assert app.paste_serial == serial and first.get_text() == ""
                assert x.get_selection_owner(app.selection.atom) == owner
                assert app.overlay.status.get_text() == "Paste shortcut in use"
            else:
                assert app.paste_serial == serial + 1, app.overlay.status.get_text()
                until(lambda: first.get_text() == text and app.pending_backup is None)
            assert app.clipboard.wait_for_text() == "Original text"
            app.overlay.dismiss_recovery()
    finally:
        if root.query_pointer().mask & X.LockMask:
            keys("key", "Caps_Lock")
        root.ungrab_key(app.v_key, X.ControlMask | X.LockMask)
        x.sync()
    first.set_text(text)

    # Inspect a freshly mapped popup before processing another GTK frame.
    from glow import RecordingGlow
    fresh_glow = RecordingGlow(app.x)
    fresh_glow.track(window.get_window())
    fresh_glow.level(.5)
    check_outline(fresh_glow)
    fresh_glow.destroy()

    from gi.repository import GdkPixbuf
    pixels = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 400, 300)
    pixels.fill(0x317baa93)
    pixels.new_subpixbuf(3, 5, 127, 189).fill(0xed081234)
    generation = app.clipboard_generation
    app.clipboard.set_image(pixels)
    until(lambda: app.clipboard_generation > generation)
    first.set_text("")
    serial = app.paste_serial
    hold("Super_L", "Alt_L")
    backup = app.recording.backup
    until(lambda: backup.ready)
    assert set(backup.values) == {x.intern_atom("image/png")}
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: first.get_text() == text and app.pending_backup is None)
    assert app.paste_serial == serial + 1
    restored = app.clipboard.wait_for_image()
    assert (restored.get_width(), restored.get_height()) == (400, 300)
    assert restored.get_pixels() == pixels.get_pixels()
    app.overlay.dismiss_recovery()
    # A PNG plus independently authored project data is a compound offer.
    # Exercise both successful and refused conversions from a widget owner.
    from selection import ClipboardBackup
    owner = Gtk.Invisible()
    owner.realize()
    clip = Gdk.SELECTION_CLIPBOARD
    png = Gdk.Atom.intern("image/png", False)
    project = Gdk.Atom.intern("application/x-test-project", False)
    Gtk.selection_add_target(owner, clip, png, 1)
    Gtk.selection_add_target(owner, clip, project, 2)
    project_bits = 8
    project_data = b"layers and editable shapes"
    refuse_project = False
    requested = []

    def offer_project(widget, data, info, timestamp):
        requested.append(info)
        if info == 1:
            data.set(png, 8, backup.values[x.intern_atom("image/png")][2])
        elif not refuse_project:
            data.set(project, project_bits, project_data)

    owner.connect("selection-get", offer_project)
    generation = app.clipboard_generation
    assert Gtk.selection_owner_set(owner, clip, Gdk.CURRENT_TIME)
    until(lambda: app.clipboard_generation > generation)
    original_owner = x.get_selection_owner(app.selection.atom)
    mixed = ClipboardBackup(app.clipboard, x, original_owner)
    until(lambda: mixed.ready)
    assert mixed.values[x.intern_atom("image/png")] == backup.values[x.intern_atom("image/png")]
    assert mixed.values[x.intern_atom(project.name())][2] == project_data
    refuse_project = True
    requested.clear()
    serial = app.paste_serial
    hold("Super_L", "Alt_L")
    until(lambda: 2 in requested)
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.recording is None and app.overlay.recovery == text)
    assert x.get_selection_owner(app.selection.atom) == original_owner and app.paste_serial == serial
    refuse_project = False
    assert bytes(app.clipboard.wait_for_contents(project).get_data()) == project_data
    app.overlay.dismiss_recovery()
    # Inspect the X property on a separate connection, outside GDK's
    # native-long representation of format-32 selection data.
    from array import array
    probe_display = display.Display()
    probe = probe_display.screen().root.create_window(0, 0, 1, 1, 0, 0, X.InputOnly, X.CopyFromParent)
    project_atom = x.intern_atom(project.name())
    probe_prop = x.intern_atom("DICTATION_PROJECT_READ")

    def read_project(bits, expected):
        probe.delete_property(probe_prop)
        probe.convert_selection(app.selection.atom, project_atom, probe_prop, X.CurrentTime)
        probe_display.flush()
        until(probe_display.pending_events)
        event = probe_display.next_event()
        assert (event.type, event.target, event.property) == (X.SelectionNotify, project_atom, probe_prop)
        result = probe.get_full_property(probe_prop, X.AnyPropertyType)
        assert (result.property_type, result.format) == (project_atom, bits)
        assert result.value == expected

    # On LP64 GTK stores two wire words in two native longs. A failed
    # backup of this format must leave the entire mixed offer in place.
    for words in ([0x89abcdef - (1 << 32), 0x12345678], []):
        project_bits = 32
        project_data = array("l", words).tobytes()
        serial = app.paste_serial
        requested.clear()
        hold("Alt_L", "Super_L")
        until(lambda: 2 in requested)
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: app.recording is None and app.overlay.recovery == text)
        assert app.paste_serial == serial
        assert x.get_selection_owner(app.selection.atom) == original_owner
        assert app.overlay.status.get_text() == "Couldn’t back up clipboard"
        read_project(32, array("I", (word & 0xffffffff for word in words)))
        app.overlay.dismiss_recovery()

    # Cross the 128 KiB property append boundary and check empty values.
    # The 16-bit case ends exactly at the per-format 8 MiB limit.
    full_project = array("H", [0xffff]) * (4 * 1024 * 1024 - 1) + array("H", [0x8123])
    for project_bits, expected in ((8, b"\xff" * 131072 + b"Z"), (16, full_project),
                                   (8, b""), (16, array("H"))):
        project_data = bytes(expected)
        generation = app.clipboard_generation
        assert Gtk.selection_owner_set(owner, clip, Gdk.CURRENT_TIME)
        until(lambda: app.clipboard_generation > generation)
        first.set_text("")
        hold("Alt_L", "Super_L")
        until(lambda: app.recording.backup.ready)
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: first.get_text() == text and app.pending_backup is None)
        read_project(project_bits, expected)
        app.overlay.dismiss_recovery()
    probe_display.close()
    # An oversized offer must keep its original owner and Copy recovery.
    original = "x" * (8 * 1024 * 1024 + 1)
    generation = app.clipboard_generation
    app.clipboard.set_text(original, -1)
    until(lambda: app.clipboard_generation > generation)
    original_owner = x.get_selection_owner(app.selection.atom)
    serial = app.paste_serial
    hold("Super_L", "Alt_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.recording is None and app.overlay.recovery == text)
    assert x.get_selection_owner(app.selection.atom) == original_owner
    assert app.paste_serial == serial and app.clipboard.wait_for_text() == original
    app.overlay.dismiss_recovery()
    generation = app.clipboard_generation
    app.clipboard.set_text("Original text", -1)
    until(lambda: app.clipboard_generation > generation)
    target = x.create_resource_object("window", xid)
    # A stable active-window property can disagree with actual keyboard focus.
    recipient = x.create_resource_object("window", int(other.stdout.readline()))
    root = x.screen().root
    root.change_property(app.active_atom, Xatom.WINDOW, 32, [recipient.id])
    x.sync()
    before_paste = app.paste_serial
    hold("Super_L", "Alt_L")
    assert not app.glow.get_visible()
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.overlay.recovery == text)
    assert first.get_text() == text and not second.get_text()
    assert app.paste_serial == before_paste and app.clipboard.wait_for_text() == "Original text"
    app.overlay.dismiss_recovery()
    root.change_property(app.active_atom, Xatom.WINDOW, 32, [xid])
    x.sync()
    original_class = target.get_wm_class()
    serial = app.paste_serial
    for wm_class in (("terminal", "XTerm"), ("uxterm", "UXTerm"), ("urxvt", "URxvt")):
        target.set_wm_class(*wm_class)
        x.sync()
        hold("Alt_L", "Super_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: app.overlay.recovery == text)
        assert app.overlay.status.get_text() == "Use Copy in this app"
        assert app.paste_serial == serial and first.get_text() == text
        assert app.clipboard.wait_for_text() == "Original text"
        app.overlay.dismiss_recovery()
    target.set_wm_class(*original_class)
    x.sync()
    # A backup can be too large or still pending at release. Explain why
    # the original clipboard and both fields were preserved.
    hold("Alt_L", "Super_L")
    until(lambda: app.recording.backup.ready)
    app.recording.backup.ready = False
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.overlay.recovery == text)
    assert app.overlay.status.get_text() == "Couldn’t back up clipboard"
    assert app.paste_serial == serial and app.clipboard.wait_for_text() == "Original text"
    app.overlay.dismiss_recovery()

    app.clipboard.set_text("Existing clipboard", -1)
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L", "key", "Tab")
    until(lambda: app.overlay.recovery is not None)
    assert second.is_focus() and not second.get_text() and first.get_text() == text
    assert app.clipboard.wait_for_text() == "Existing clipboard"
    app.overlay.copy_recovery()
    assert app.x.get_selection_owner(app.selection.atom) == app.selection.window
    assert app.clipboard.wait_for_text() == text
    app.clipboard.set_text("Late Tab sentinel", -1)
    # Input after the early event drain but before the final server grab.
    hold("Super_L", "Alt_L")
    grab = app.x.grab_server
    def tab_then_grab():
        keys("key", "Tab")
        grab()
    app.x.grab_server = tab_then_grab
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: app.overlay.recovery is not None)
    app.x.grab_server = grab
    assert app.clipboard.wait_for_text() == "Late Tab sentinel" and first.get_text() == text and not second.get_text()
    app.overlay.dismiss_recovery()

    # GTK reuses its owner window for a fresh copy just before the final guard.
    hold("Super_L", "Alt_L")
    previous_owner = app.x.get_selection_owner(app.selection.atom)
    def copy_then_grab():
        app.clipboard.set_text("Newer clipboard", -1)
        Gdk.Display.get_default().sync()
        assert app.x.get_selection_owner(app.selection.atom) == previous_owner
        grab()
    app.x.grab_server = copy_then_grab
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: app.overlay.recovery is not None)
    app.x.grab_server = grab
    assert app.clipboard.wait_for_text() == "Newer clipboard"
    assert first.get_text() == text and not second.get_text()
    app.overlay.dismiss_recovery()

    # XI 2.1 must report input while another client has grabbed the keyboard.
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.recording.released)
    grabbed = x.create_resource_object("window", xid)
    assert grabbed.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime) == X.GrabSuccess
    keys("key", "Tab")
    second.grab_focus()
    x.ungrab_keyboard(X.CurrentTime)
    x.sync()
    until(lambda: app.overlay.recovery is not None)
    assert not second.get_text() and first.get_text() == text
    app.overlay.dismiss_recovery()
    # Even without intervening input, a grab can divert the synthetic paste.
    popup = x.screen().root.create_window(0, 0, 8, 8, 0, 0, X.InputOnly, X.CopyFromParent)
    popup.map()
    x.sync()
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.recording.released)
    assert popup.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime) == X.GrabSuccess
    try:
        until(lambda: app.overlay.recovery is not None)
        assert app.clipboard.wait_for_text() == "Newer clipboard" and not second.get_text()
    finally:
        x.ungrab_keyboard(X.CurrentTime)
        popup.destroy()
        x.sync()
    app.overlay.dismiss_recovery()

    # Like Zed/arboard, the focused GTK window and its selection reader
    # belong to one process but use different X connections.
    first.grab_focus()
    reader = x.screen().root.create_window(0, 0, 1, 1, 0, 0, X.InputOnly, X.CopyFromParent)
    prop = x.intern_atom("DICTATION_TEST_PASTE")
    utf8 = x.intern_atom("UTF8_STRING")
    delayed = []
    def defer_paste(entry):
        entry.stop_emission_by_name("paste-clipboard")
        delayed.append((entry, Gtk.get_current_event_time()))

    def native_paste_refused(entry):
        # GTK tries UTF8_STRING, COMPOUND_TEXT, then STRING. Wait until the
        # terminal response is on the wire before allowing Copy or Resume.
        serve = app.selection.serve
        targets = []
        def observe(request, **kwargs):
            serve(request, **kwargs)
            targets.append(request.target)
        app.selection.serve = observe
        try:
            entry.emit("paste-clipboard")
            until(lambda: Xatom.STRING in targets)
            assert utf8 in targets and x.intern_atom("COMPOUND_TEXT") in targets
        finally:
            app.selection.serve = serve

    handler = first.connect("paste-clipboard", defer_paste)
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: bool(delayed))
    first.disconnect(handler)
    _, key_time = delayed.pop()
    assert key_time != X.CurrentTime
    def other_read(expected, command="read", target=utf8):
        recipient.delete_property(prop)
        x.sync()
        other.stdin.write(command + "\n")
        other.stdin.flush()
        until(lambda: recipient.get_full_property(prop, target) is not None)
        assert recipient.get_full_property(prop, target).value == expected

    other_read(b"Newer clipboard")
    assert app.pending_backup is not None
    def secondary_read(expected, timestamp, target=utf8, queued_input=None):
        reader.delete_property(prop)
        reader.convert_selection(app.selection.atom, target, prop, timestamp)
        x.sync()
        if queued_input:
            queued_input()
        def notified():
            while x.pending_events():
                event = x.next_event()
                if event.type == X.SelectionNotify and event.requestor == reader:
                    assert (event.selection, event.target, event.time) == (app.selection.atom, target, timestamp)
                    assert event.property == (X.NONE if expected is None else prop)
                    return True
        until(notified)
        result = reader.get_full_property(prop, X.AnyPropertyType)
        value = None if result is None else result.value
        if result is not None and target in (app.selection.targets, app.selection.timestamp):
            expected_type = Xatom.ATOM if target == app.selection.targets else Xatom.INTEGER
            assert result.property_type == expected_type and result.format == 32
            value = list(value)
        elif result is not None:
            assert result.property_type == target
        assert value == expected, (value, expected)
        return value

    secondary_read(text.encode(), key_time)
    until(lambda: app.pending_backup is None)
    assert app.clipboard.wait_for_text() == "Newer clipboard"

    secondary_read(text.encode(), key_time)
    keys("key", "Tab")
    until(lambda: window.get_focus() is second)
    secondary_read(None, key_time)
    assert not app.paused_clients
    assert app.clipboard.wait_for_text() == "Newer clipboard"
    first.grab_focus()
    assert app.overlay.recovery == text
    app.overlay.dismiss_recovery()

    # A transient switch can leave the snapshot identical when the old
    # timestamp is presented. Exercise both X focus and the WM active window.
    for redirect in ("focus", "active window", "queued CurrentTime", "expiry"):
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Alt_L", "Super_L")
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        _, stamp = delayed.pop()
        secondary_read(text.encode(), stamp)
        until(lambda: app.pending_backup is None)
        if redirect == "focus":
            recipient.set_input_focus(X.RevertToParent, X.CurrentTime)
            x.create_resource_object("window", xid).set_input_focus(X.RevertToParent, X.CurrentTime)
        elif redirect == "active window":
            for active in (recipient.id, xid):
                x.screen().root.change_property(app.active_atom, Xatom.WINDOW, 32, [active])
        elif redirect == "queued CurrentTime":
            secondary_read(None, X.CurrentTime, queued_input=lambda: keys("key", "Right"))
            secondary_read(b"Newer clipboard", X.CurrentTime)
        else:
            until(lambda: app.selection.replay is None)
        x.sync()
        secondary_read(None, stamp)
        assert not app.paused_clients and app.overlay.recovery == text
        assert not app.root.get_attributes().your_event_mask
        app.overlay.dismiss_recovery()

    # arboard-style readers use CurrentTime even inside the V handler.
    # Exercise the value the field would actually insert, including recovery.
    generation = app.clipboard_generation
    app.clipboard.set_text("CurrentTime sentinel", -1)
    until(lambda: app.clipboard_generation > generation)
    handler = first.connect("paste-clipboard", defer_paste)
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: bool(delayed))
    first.disconnect(handler)
    entry, current_gesture = delayed.pop()
    offered = [app.selection.targets, app.selection.timestamp, *app.selection.formats]
    entry.set_text(secondary_read(text.encode(), X.CurrentTime).decode())
    first_read = time.monotonic()
    until(lambda: time.monotonic() >= first_read + .20)
    secondary_read(offered, X.CurrentTime, app.selection.targets)
    # Chrome's final read can follow the first payload's 350 ms quiet timer.
    until(lambda: time.monotonic() >= first_read + .40)
    assert app.pending_backup is not None
    secondary_read(text.encode(), X.CurrentTime)
    # One paste can use both timestamps, and can try an unsupported format
    # before requesting its final payload. Keep the offer across each read.
    for target, expected in ((app.selection.targets, offered), (app.selection.utf8, text.encode()),
                             (x.intern_atom("COMPOUND_TEXT"), None)):
        wake = time.monotonic() + .21
        until(lambda: time.monotonic() >= wake)
        secondary_read(expected, current_gesture, target)
    wake = time.monotonic() + .21
    until(lambda: time.monotonic() >= wake)
    entry.set_text(secondary_read(text.encode(), X.CurrentTime).decode())
    until(lambda: app.pending_backup is None and app.overlay.recovery == text)
    assert entry.get_text() == text and not app.paused_clients
    secondary_read(text.encode(), current_gesture)
    xres = app.selection.xres
    app.selection.xres = None
    try:
        secondary_read(None, current_gesture)
    finally:
        app.selection.xres = xres
    secondary_read(b"CurrentTime sentinel", X.CurrentTime)
    # The server already queued the conversion when the pointer redirected
    # the gesture. Both events await dispatch on the selection connection.
    secondary_read(None, current_gesture, queued_input=lambda: keys("click", "1"))
    first.grab_focus()
    assert not app.paused_clients
    app.overlay.dismiss_recovery()

    # Typing ends a quiet offer without replay. If the editor still wants
    # data after the key, protect the field through all its fallback reads.
    for delayed_read in (False, True):
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Alt_L", "Super_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        entry, stamp = delayed.pop()
        entry.set_text(secondary_read(text.encode(), X.CurrentTime).decode())
        entry.set_position(-1)
        if delayed_read:
            secondary_read(None, X.CurrentTime, queued_input=lambda: keys("key", "x"))
            secondary_read(None, X.CurrentTime)
            other_read(b"CurrentTime sentinel")
            assert app.overlay.resume.get_visible()
            app.overlay.resume.clicked()
        else:
            keys("key", "x")
            until(lambda: app.pending_backup is None)
            assert not app.paused_clients
            secondary_read(b"CurrentTime sentinel", X.CurrentTime)
        assert entry.get_text() == text + "x"
        secondary_read(None, stamp)
        app.overlay.dismiss_recovery()

    # A clipboard manager can read the original selection just before Ctrl+V.
    # Queue the conversion and the key on the server before the daemon runs.
    for source in ("other app", "recipient", "unknown"):
        first.set_text("")
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Alt_L", "Super_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        delayed.pop()
        secondary_read(text.encode(), X.CurrentTime)
        if source != "recipient":
            recipient.delete_property(prop)
            x.sync()
            other.stdin.write("queued-read\n")
            other.stdin.flush()
            assert other.stdout.readline().strip() == "queued"
        xres = app.selection.xres
        try:
            if source == "unknown":
                app.selection.xres = None
            if source == "recipient":
                secondary_read(None, X.CurrentTime, queued_input=lambda: keys("key", "ctrl+v"))
            else:
                keys("key", "ctrl+v")
            until(lambda: app.pending_backup is None)
        finally:
            app.selection.xres = xres
        if source == "other app":
            until(lambda: first.get_text() == "CurrentTime sentinel")
            assert recipient.get_full_property(prop, utf8).value == b"CurrentTime sentinel"
            assert not app.paused_clients
        else:
            secondary_read(None, X.CurrentTime)
            assert first.get_text() == "" and app.overlay.resume.get_visible()
            app.overlay.resume.clicked()
        app.overlay.dismiss_recovery()

    # An editor may still be negotiating at the hard timeout. Its next
    # untagged conversion must not paste the restored clipboard into the field.
    handler = first.connect("paste-clipboard", defer_paste)
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: bool(delayed))
    first.disconnect(handler)
    delayed.pop()
    secondary_read(text.encode(), X.CurrentTime)
    # Some editors ask when the clipboard was claimed before choosing a
    # format. Their following payload read is still part of this paste.
    first_read = time.monotonic()
    until(lambda: time.monotonic() >= first_read + .225)
    secondary_read([app.selection.time], X.CurrentTime, app.selection.timestamp)
    until(lambda: time.monotonic() >= first_read + .45)
    secondary_read(text.encode(), X.CurrentTime)
    deadline = time.monotonic() + 3
    while app.pending_backup is not None and time.monotonic() < deadline:
        secondary_read(offered, X.CurrentTime, app.selection.targets)
        wake = time.monotonic() + .12
        until(lambda: app.pending_backup is None or time.monotonic() >= wake)
    assert app.pending_backup is None
    secondary_read(None, X.CurrentTime)
    other_read(b"CurrentTime sentinel")
    assert app.overlay.recovery == text and app.overlay.resume.get_visible()
    app.overlay.resume.clicked()
    secondary_read(b"CurrentTime sentinel", X.CurrentTime)
    app.overlay.dismiss_recovery()

    # The request reaches X before the cutoff but the dictation event loop
    # can't answer until afterward. Check both an unread and an active offer.
    for already_read in (False, True):
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Alt_L", "Super_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        delayed.pop()
        if already_read:
            secondary_read(text.encode(), X.CurrentTime)
        def past_deadline():
            time.sleep(max(0, app.replay_deadline - time.monotonic()) + .025)
        secondary_read(None, X.CurrentTime, queued_input=past_deadline)
        assert app.overlay.resume.get_visible() and app.overlay.recovery == text
        other_read(b"CurrentTime sentinel")
        app.overlay.resume.clicked()
        app.overlay.dismiss_recovery()

    # A key after dispatch but before the application's first read can
    # change the field. Keep the transcript for recovery in this case.
    handler = first.connect("paste-clipboard", defer_paste)
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: bool(delayed))
    first.disconnect(handler)
    delayed.pop()
    secondary_read(None, X.CurrentTime, queued_input=lambda: keys("key", "Right"))
    until(lambda: app.overlay.resume.is_visible() and app.pending_backup is None)
    app.overlay.dismiss_recovery()
    assert not app.overlay.get_visible()
    os.kill(os.getpid(), signal.SIGUSR1)  # Last Dictation launcher
    until(lambda: app.overlay.resume.get_mapped())
    assert app.overlay.status.get_text() == "Auto-paste paused"
    assert next(iter(app.paused_clients.values())) in app.overlay.label.get_text()
    assert not app.overlay.copy_button.get_visible()
    secondary_read(None, X.CurrentTime)
    app.show_last()
    assert len(app.overlay.pending) == 1
    app.overlay.resume.clicked()
    secondary_read(b"CurrentTime sentinel", X.CurrentTime)
    assert not app.paused_clients and not app.overlay.get_visible()

    # The first CurrentTime conversion can precede GTK's actual insertion.
    # Tab changes the focused entry without changing the X11 target window.
    for clipboard_kind, queued_read in product(("text", "no owner", "image", "empty text"), (True, False)):
        app.clipboard.set_text("Newer clipboard", -1)
        if clipboard_kind == "image":
            app.clipboard.set_image(pixels)
        elif clipboard_kind == "empty text":
            app.clipboard.set_text("", -1)
        elif clipboard_kind == "no owner":
            app.clipboard.clear()
            until(lambda: not app.x.get_selection_owner(app.selection.atom))
        first.grab_focus()
        handler = first.connect("paste-clipboard", defer_paste)
        cards_before = len(app.overlay.pending)
        hold("Super_L", "Alt_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        delayed.pop()
        secondary_read(text.encode(), X.CurrentTime)
        assert app.pending_backup is not None
        assert not app.overlay.status.get_text().startswith("Sent")
        if not queued_read:
            # No follow-up read before the quiet timer. GTK's real paste
            # handler below first asks for data after focus and restoration.
            keys("key", "Tab")
        else:
            secondary_read(None, X.CurrentTime, app.selection.targets, queued_input=lambda: keys("key", "Tab"))
        until(lambda: second.has_focus() and app.pending_backup is None)
        keep = "KEEP THIS SELECTION"
        second.set_text(keep)
        second.select_region(0, -1)
        if clipboard_kind == "no owner":
            second.emit("paste-clipboard")
            # The X server answers GTK directly when there is no owner.
            until_time = time.monotonic() + .15
            until(lambda: time.monotonic() >= until_time)
        elif clipboard_kind == "text" and not queued_read:
            serial = app.paste_serial
            hold("Alt_L", "Super_L")
            native_paste_refused(second)
            keys("keyup", "Super_L", "keyup", "Alt_L")
            until(lambda: app.recording is None)
            assert app.paste_serial == serial and app.overlay.recovery == text
            app.overlay.dismiss_recovery()
        else:
            native_paste_refused(second)
        if clipboard_kind == "text":
            # A queued conversion before the physical V cannot be attributed
            # to this new paste, even when our passive grab catches the V.
            secondary_read(None, X.CurrentTime, queued_input=lambda: keys("key", "ctrl+v"))
            secondary_read(None, X.CurrentTime)
        assert second.get_text() == keep and second.get_selection_bounds() == (0, len(keep))
        status = "Sent to app" if not queued_read and clipboard_kind == "no owner" else "Auto-paste paused"
        assert app.overlay.status.get_text().startswith(status)
        assert app.overlay.resume.is_visible() and app.overlay.recovery == text
        assert len(app.overlay.pending) == cards_before + 1
        if clipboard_kind == "no owner":
            assert not app.x.get_selection_owner(app.selection.atom)
        elif clipboard_kind == "image":
            png_atom = x.intern_atom("image/png")
            secondary_read(None, X.CurrentTime, app.selection.targets)
            secondary_read(None, X.CurrentTime, png_atom)
            assert not app.clipboard.wait_is_image_available()
            assert app.clipboard.wait_for_image() is None
            other_read(backup.values[png_atom][2], "image/png", png_atom)
        else:
            other_read(b"Newer clipboard" if clipboard_kind == "text" else b"")
        if clipboard_kind in ("image", "empty text"):
            app.overlay.resume.clicked()
            if clipboard_kind == "image":
                assert app.clipboard.wait_for_image().get_pixels() == pixels.get_pixels()
            else:
                secondary_read(b"", X.CurrentTime)
            app.overlay.copy_recovery()
        else:
            app.overlay.copy_recovery()
            other_read(text.encode())
            secondary_read(None, X.CurrentTime)
            app.overlay.resume.clicked()
        keys("key", "ctrl+v")
        until(lambda: second.get_text() == text)
        second.set_text("")
        assert not app.paused_clients and len(app.overlay.pending) == cards_before

    for gesture, queued_read in product((("click", "1"), ("key", "alt+Tab")), (False, True)):
        first.grab_focus()
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Super_L", "Alt_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        delayed.pop()
        secondary_read(text.encode(), X.CurrentTime)
        keys("key", "Return")
        until(lambda: app.pending_read == "navigation")
        def switch_window():
            keys(*gesture)
            recipient.set_input_focus(X.RevertToParent, X.CurrentTime)
            x.sync()
        if queued_read:
            secondary_read(None, X.CurrentTime, queued_input=switch_window)
        else:
            switch_window()
        until(lambda: app.pending_backup is None)
        client = app.selection.client_id(xid)
        assert client in app.paused_clients
        assert (client in app.navigation_guards) == (not queued_read), gesture
        secondary_read(None, X.CurrentTime)
        assert client not in app.navigation_guards and app.overlay.recovery == text
        app.overlay.resume.clicked()
        app.overlay.dismiss_recovery()
        x.create_resource_object("window", xid).set_input_focus(X.RevertToParent, X.CurrentTime)
        x.sync()

    # A passive synchronous grab can delay a real Ctrl+V even when there
    # is no longer a dictation clipboard to protect. Check the X server's
    # actual grab table from the fixture's independent connection.
    target_window = x.create_resource_object("window", xid)

    def paste_key_available():
        conflict = error.CatchError(error.BadAccess)
        target_window.grab_key(app.v_key, X.ControlMask, False, X.GrabModeAsync, X.GrabModeAsync,
                               onerror=conflict)
        x.sync()
        if conflict.get_error():
            return False
        target_window.ungrab_key(app.v_key, X.ControlMask)
        x.sync()
        return True

    for takeover in ("new copy", "new copy after empty backup", "clear", "lock"):
        app.clipboard.set_text("Before navigation", -1)
        if takeover == "new copy after empty backup":
            app.clipboard.clear()
            until(lambda: not app.x.get_selection_owner(app.selection.atom))
        first.grab_focus()
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Super_L", "Alt_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        delayed.pop()
        secondary_read(text.encode(), X.CurrentTime)
        keys("key", "Tab")
        until(lambda: second.has_focus() and app.pending_backup is None)
        app.x.sync()
        assert not paste_key_available(), takeover
        if takeover == "clear":
            from Xlib.protocol import request
            request.SetSelectionOwner(display=x.display, window=X.NONE, selection=app.selection.atom,
                                      time=X.CurrentTime)
            x.sync()
            app.events()
        elif takeover != "lock":
            generation = app.clipboard_generation
            app.clipboard.set_text("Fresh copy", -1)
            until(lambda: app.clipboard_generation > generation)
        else:
            app.lock_changed(None, None, "ActiveChanged", GLib.Variant("(b)", (True,)))
        app.x.sync()
        assert paste_key_available(), takeover
        if app.locked:
            secondary_read(None, X.CurrentTime)
            assert not app.overlay.get_visible() and not app.overlay.pending
            app.lock_changed(None, None, "ActiveChanged", GLib.Variant("(b)", (False,)))
            assert not app.overlay.get_visible() and not app.overlay.pending
            secondary_read(None, X.CurrentTime)
            assert app.overlay.resume.get_mapped() and app.overlay.recovery is None
            assert not app.overlay.copy_button.get_visible()
            app.overlay.recover_confirmed("Other app transcript", show=True)
            unrelated = app.overlay.confirmed_card
            secondary_read(None, X.CurrentTime)
            assert app.overlay.recovery is None and app.overlay.resume.get_mapped()
            assert app.overlay.confirmed_card is unrelated and unrelated in app.overlay.pending
        elif takeover != "clear":
            second.set_text("")
            keys("key", "ctrl+v")
            until(lambda: second.get_text() == "Fresh copy")
        for client in list(app.paused_clients):
            app.resume_client(client)
        app.overlay.clear_recoveries()
        second.set_text("")

    # Both fields belong to one X client. A late reader from the first
    # field must never consume the second transcript when the first expires.
    first.grab_focus()
    ignored = first.connect("paste-clipboard", defer_paste)
    generation = app.clipboard_generation
    app.clipboard.set_text("Original before two holds", -1)
    until(lambda: app.clipboard_generation > generation)
    audio.with_suffix(".txt").write_text("Ignored transcript")
    hold("Super_L", "Alt_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: bool(delayed))
    first.disconnect(ignored)
    assert app.overlay.get_mapped() and app.overlay.status.get_text() == "Waiting for app"
    assert app.overlay.label.get_text() == "Ignored transcript"
    assert not app.overlay.actions.get_visible()
    # TARGETS alone must still expire to Copy/Resume recovery.
    secondary_read(offered, X.CurrentTime, app.selection.targets)
    assert app.selection.replay is None
    # The same GTK process reads outside the shortcut handler. It must
    # neither see either clipboard value nor acknowledge A's shortcut.
    ordinary = []
    app.clipboard.request_text(lambda _, value, _data: ordinary.append(value), None)
    until(lambda: bool(ordinary))
    assert ordinary == [None] and app.pending_backup is not None
    other_read(b"Original before two holds")
    until(lambda: app.pending_backup is None and app.overlay.resume.is_visible())
    assert app.overlay.status.get_text().startswith("App didn’t read the paste")
    assert app.overlay.copy_button.get_mapped() and app.overlay.recovery == "Ignored transcript"
    second.grab_focus()
    audio.with_suffix(".txt").write_text("Second transcript")
    hold("Super_L", "Alt_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.pending_backup is None and app.overlay.recovery == "Second transcript")
    assert app.overlay.resume.is_visible()
    # A hold started *after* expiry also uses Copy, even when another field
    # in the same client still has a deferred paste request.
    audio.with_suffix(".txt").write_text("Third transcript")
    hold("Alt_L", "Super_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: app.overlay.recovery == "Third transcript")
    first.set_text("")
    app.overlay.dismiss_recovery()
    assert app.overlay.recovery == "Second transcript"
    app.overlay.copy_recovery()
    other_read(b"Second transcript")
    secondary_read(None, X.CurrentTime)
    secondary_read(None, X.CurrentTime)
    entry, key_time = delayed.pop()
    secondary_read(None, key_time)
    # A toolkit that cached the unavailable formats must be told to query
    # again when Resume makes the copied text readable.
    previous_time = app.selection.time
    changes = []
    listener = app.clipboard.connect("owner-change", lambda _, event: changes.append(event.selection_time))
    app.overlay.resume.clicked()
    until(lambda: app.selection.time != previous_time and app.selection.time in changes)
    app.clipboard.disconnect(listener)
    secondary_read(None, key_time)
    assert not first.get_text() and not second.get_text()
    keys("key", "ctrl+v")
    until(lambda: second.get_text() == "Second transcript")
    second.set_text("")
    assert app.overlay.recovery == "Ignored transcript"
    assert not app.overlay.resume.get_visible() and not app.paused_clients
    app.overlay.dismiss_recovery()
    # A fresh copy before expiry belongs to the external owner. When a later
    # paste targets another X client, the paused client can still read its copy.
    first.grab_focus()
    handler = first.connect("paste-clipboard", defer_paste)
    hold("Super_L", "Alt_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: bool(delayed))
    first.disconnect(handler)
    generation = app.clipboard_generation
    def replace_selection():
        app.clipboard.set_text("Copied during pending paste", -1)
        Gdk.Display.get_default().sync()
    secondary_read(None, delayed[-1][1], queued_input=replace_selection)
    until(lambda: app.clipboard_generation > generation)
    until(lambda: app.pending_backup is None and app.overlay.resume.is_visible())

    x.screen().root.change_property(app.active_atom, Xatom.WINDOW, 32, [recipient.id])
    recipient.set_input_focus(X.RevertToParent, X.CurrentTime)
    x.sync()
    audio.with_suffix(".txt").write_text("Other client transcript")
    hold("Alt_L", "Super_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.pending_backup is not None)
    delayed.pop()[0].emit("paste-clipboard")
    until(lambda: first.get_text() == "Copied during pending paste")
    other_read(b"Other client transcript", "key-time")
    until(lambda: app.pending_backup is None)
    assert app.clipboard.wait_for_text() == "Copied during pending paste"
    assert app.overlay.recovery == "Other client transcript"
    app.overlay.dismiss_recovery()
    x.screen().root.change_property(app.active_atom, Xatom.WINDOW, 32, [xid])
    x.create_resource_object("window", xid).set_input_focus(X.RevertToParent, X.CurrentTime)
    xres = app.selection.xres
    app.selection.xres = None
    try:
        assert app.selection.client_id(reader.id) != app.selection.client_id(xid)
        assert app.selection.client_id(reader.id) == ("connection", x.display.info.resource_id_base)
    finally:
        app.selection.xres = xres
    x.sync()
    until(lambda: app.overlay.recovery is not None)
    app.overlay.resume.clicked()
    assert not app.paused_clients
    app.overlay.dismiss_recovery()

    # Without a verified focused process a second connection might otherwise
    # paste the previous clipboard, so send no shortcut at all.
    app.selection.xres = None
    try:
        serial = app.paste_serial
        hold("Alt_L", "Super_L")
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: app.overlay.recovery == "Other client transcript")
        assert app.paste_serial == serial and app.pending_backup is None
        app.overlay.dismiss_recovery()
    finally:
        app.selection.xres = xres

    # An empty selection and an intervening owner cannot tell us whether
    # the first shortcut was consumed. Copy must guard either recovery card.
    for intervening_copy in (False, True):
        app.clipboard.set_text("Clipboard before A", -1)
        if not intervening_copy:
            app.clipboard.clear()
            until(lambda: not app.x.get_selection_owner(app.selection.atom))
        first.set_text("")
        first.grab_focus()
        handler = first.connect("paste-clipboard", defer_paste)
        hold("Super_L", "Alt_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        until(lambda: bool(delayed))
        first.disconnect(handler)
        second.grab_focus()
        audio.with_suffix(".txt").write_text("Recovered B")
        hold("Super_L", "Alt_L")
        keys("keyup", "Alt_L", "keyup", "Super_L")
        if intervening_copy:
            assert app.pending_backup is not None
            app.clipboard.set_text("External copy", -1)
            Gdk.Display.get_default().sync()
            owner = app.x.get_selection_owner(app.selection.atom)
            assert owner and owner != app.selection.window
        until(lambda: app.overlay.recovery == "Recovered B" and app.recording is None)
        if intervening_copy:
            assert app.x.get_selection_owner(app.selection.atom) == owner
            other_read(b"External copy")
        app.overlay.copy_recovery()
        assert app.clipboard.wait_for_text() is None
        assert app.clipboard.wait_for_text() is None
        other_read(b"Recovered B")
        entry, expired_time = delayed.pop()
        native_paste_refused(entry)
        assert not first.get_text()
        app.overlay.resume.clicked()
        secondary_read(None, expired_time)
        keys("key", "ctrl+v")
        until(lambda: second.get_text() == "Recovered B")
        assert not first.get_text()
        second.set_text("")
        assert not app.overlay.resume.get_visible()
        app.overlay.dismiss_recovery()

    app.clipboard.set_text("Restored compound text", -1)
    # A field can accept Ctrl+V and defer reading the selection until the next hold.
    first.set_text("")
    first.grab_focus()
    handler = first.connect("paste-clipboard", defer_paste)
    audio.with_suffix(".txt").write_text("First delayed transcript")
    hold("Super_L", "Alt_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: bool(delayed))
    first.disconnect(handler)
    second.grab_focus()
    audio.with_suffix(".txt").write_text("Second delayed transcript")
    hold("Super_L", "Alt_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: app.recording is not None and app.recording.got_final)
    assert not second.get_text()
    delayed.pop()[0].emit("paste-clipboard")
    until(lambda: app.pending_backup is None and app.overlay.recovery == "Second delayed transcript")
    assert not first.get_text() and not second.get_text()
    compound = Gdk.Atom.intern("COMPOUND_TEXT", False)
    def compound_read():
        data = app.clipboard.wait_for_contents(compound)
        if data is None:
            return None
        return data.get_data_type().name(), data.get_format(), bytes(data.get_data() or b"")
    assert compound_read() is None
    assert compound_read() is None
    app.overlay.resume.clicked()
    assert compound_read() == ("COMPOUND_TEXT", 8, b"Restored compound text")
    reader.destroy()
    while app.overlay.recovery is not None:
        app.overlay.dismiss_recovery()

    # Consecutive GTK pastes retain only the latest acknowledged card.
    for entry, transcript in ((first, "Direct A"), (second, "Direct B")):
        entry.grab_focus()
        audio.with_suffix(".txt").write_text(transcript)
        hold("Alt_L", "Super_L")
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: entry.get_text() == transcript and app.pending_backup is None)
    assert len(app.overlay.pending) == 1 and app.overlay.recovery == "Direct B"
    assert app.overlay.status.get_text() == "Sent to app"
    until(lambda: not app.overlay.get_visible(), 6)
    os.kill(os.getpid(), signal.SIGUSR1)
    until(lambda: app.overlay.get_visible() and app.overlay.recovery == "Direct B")
    assert window.get_focus() is second
    app.overlay.dismiss_recovery()
    second.set_text("")
    hold("Alt_L", "Super_L")
    app.worker.kill()
    until(lambda: app.overlay.recovery == "Live words")
    assert not second.get_text()
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: not app.held)
    app.overlay.dismiss_recovery()

    # A hold refused during finalization stays visibly mic-off until release,
    # including after recovery or the normal no-speech dismissal timer.
    for result in ("Earlier hold transcript", ""):
        audio.with_suffix(".txt").write_text(result)
        hold("Alt_L", "Super_L")
        previous = app.recording
        keys("keyup", "Super_L")
        until(lambda: previous.released is not None)
        keys("keydown", "Super_L")
        notice = app.overlay.hold_notice
        until(notice.get_mapped)
        assert app.recording is previous and app.overlay.label.get_text() == "Live words"
        assert "release and press again" in notice.get_text()
        until(lambda: app.recording is None)
        if result:
            assert app.overlay.recovery == result and app.overlay.actions.get_mapped()
        else:
            deadline = time.monotonic() + 2.4
            until(lambda: time.monotonic() >= deadline)
        assert app.overlay.label.get_text() == (result or "No speech heard")
        assert app.held and notice.get_mapped() and app.recording is None
        assert window.get_focus() is second and app.focus() == previous.target
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: not app.held)
        assert not notice.get_visible()
        if result:
            assert app.overlay.recovery == result and app.overlay.get_visible()
            app.overlay.dismiss_recovery()
        else:
            assert not app.overlay.get_visible()
    hold("Alt_L", "Super_L")
    warm_worker = app.worker
    keys("key", "Escape", "keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: app.recording is None)
    assert not second.get_text() and app.overlay.label.get_text() == "Cancelled"
    assert app.worker is warm_worker and warm_worker.poll() is None
    app.stop_worker()

    app.clipboard.set_text("Temporary value", -1)
    app.clipboard.clear()
    until(lambda: not app.x.get_selection_owner(app.selection.atom))
    early_reads = []
    def read_before_default(_entry):
        early_reads.append(app.clipboard.wait_for_text())
        idle = []
        GLib.idle_add(lambda: idle.append(True))
        until(lambda: bool(idle))
    handler = second.connect("paste-clipboard", read_before_default)
    audio.with_suffix(".txt").write_text("Empty clipboard start")
    hold("Super_L", "Alt_L")
    keys("keyup", "Alt_L", "keyup", "Super_L")
    until(lambda: second.get_text() == "Empty clipboard start")
    assert early_reads == ["Empty clipboard start"]
    second.disconnect(handler)
    # Typing after the text actually lands must leave the next hold usable,
    # including when there was no previous clipboard owner to restore.
    keys("key", "x")
    until(lambda: second.get_text() == "Empty clipboard startx" and app.pending_backup is None)
    assert not app.paused_clients and not app.overlay.resume.get_visible()
    serial = app.paste_serial
    audio.with_suffix(".txt").write_text("Again")
    hold("Alt_L", "Super_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: second.get_text() == "Empty clipboard startxAgain")
    until(lambda: app.pending_backup is None)
    assert app.paste_serial == serial + 1 and not app.paused_clients
    assert not app.x.get_selection_owner(app.selection.atom)
    second.set_text("")
    app.overlay.dismiss_recovery()

    # An ordinary read *inside* GTK's key handler and the entry's default
    # paste can have identical wire fields, including requestor and time.
    fields = []
    serve = app.selection.serve
    def observe(request, **kwargs):
        if request.target in app.selection.formats:
            fields.append((request.requestor.id, request.selection, request.target,
                           request.property, request.time))
        serve(request, **kwargs)
    app.selection.serve = observe
    generation = app.clipboard_generation
    app.clipboard.set_text("Before GTK handler", -1)
    until(lambda: app.clipboard_generation > generation)
    observed = []
    def inspect_before_paste(entry):
        observed.append(app.clipboard.wait_for_text())
        # Ensure the later reads really do run after the idle restoration.
        until(lambda: app.pending_backup is None)
        plain = Gdk.Atom.intern("STRING", False)
        observed.append(bytes(app.clipboard.wait_for_contents(plain).get_data()).decode())
    handler = second.connect("paste-clipboard", inspect_before_paste)
    audio.with_suffix(".txt").write_text("Intended field text")
    hold("Alt_L", "Super_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: second.get_text() == "Intended field text")
    second.disconnect(handler)
    gesture = fields[-3:]
    assert observed == ["Intended field text"] * 2
    assert gesture[0] == gesture[2] and gesture[0][-1] != X.CurrentTime, gesture
    assert gesture[1][-1] == gesture[0][-1] and gesture[1][2] != gesture[0][2], gesture
    assert app.overlay.recovery == "Intended field text"
    assert app.clipboard.wait_for_text() == "Before GTK handler"
    other_read(b"Before GTK handler")
    # The GTK default paste still carries the original event time after a
    # nested event loop moved the caret inside the same entry.
    second.set_text("AB")
    second.set_position(0)
    before_default = []
    def move_before_default(entry):
        preflight = app.clipboard.wait_for_text()
        until(lambda: app.pending_backup is None)
        keys("key", "Right")
        until(lambda: entry.get_position() == 1)
        before_default.append((preflight, len(fields), Gtk.get_current_event_time()))
    handler = second.connect("paste-clipboard", move_before_default)
    hold("Alt_L", "Super_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: before_default and len(fields) > before_default[0][1])
    second.disconnect(handler)
    preflight, _, timestamp = before_default[0]
    assert preflight == "Intended field text" and fields[-1][-1] == timestamp != X.CurrentTime
    # Let GTK process SelectionNotify and finish its asynchronous insertion.
    delivered = time.monotonic() + .15
    until(lambda: time.monotonic() >= delivered)
    assert (second.get_text(), second.get_position()) == ("AB", 1)
    assert not app.paused_clients
    # A newer acknowledged paste must not revive A, even when replayed by
    # the same process on another connection.
    reader = x.screen().root.create_window(0, 0, 1, 1, 0, 0, X.InputOnly, X.CopyFromParent)
    audio.with_suffix(".txt").write_text("Later transcript")
    second.set_text("")
    hold("Alt_L", "Super_L")
    keys("keyup", "Super_L", "keyup", "Alt_L")
    until(lambda: second.get_text() == "Later transcript")
    secondary_read(None, gesture[0][-1])
    assert app.clipboard.wait_for_text() == "Before GTK handler"
    # Lock while the latest conversion still has replayable text.
    current_time = app.selection.replay[0]
    app.lock_changed(None, None, "ActiveChanged", GLib.Variant("(b)", (True,)))
    assert app.selection.replay is None and not app.overlay.pending
    app.show_last()
    assert not app.overlay.get_visible() and app.overlay.confirmed_card is None
    secondary_read(None, current_time)
    other_read(b"Before GTK handler")
    app.lock_changed(None, None, "ActiveChanged", GLib.Variant("(b)", (False,)))

    # A wrapped server timestamp is indistinguishable from an old request.
    # Simulate just the repeated event timestamp on the dispatched shortcut.
    from unittest.mock import patch
    handler = second.connect("paste-clipboard", defer_paste)
    audio.with_suffix(".txt").write_text("Wrapped event")
    dispatch = app.selection.dispatch
    with patch.object(app.selection, "dispatch", lambda _: dispatch(gesture[0][-1])):
        hold("Alt_L", "Super_L")
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: bool(delayed) and app.selection.press_time == gesture[0][-1])
    second.disconnect(handler)
    entry, _ = delayed.pop()
    secondary_read(None, X.CurrentTime)
    secondary_read(None, gesture[0][-1])
    assert app.pending_backup is not None
    until(lambda: app.overlay.recovery == "Wrapped event")
    assert entry.get_text() == "Later transcript"
    other_read(b"Before GTK handler")

    # When the timestamp table is full, a fresh hold goes to recovery and
    # old timestamps still guard a later explicit Copy.
    app.overlay.resume.clicked()
    serial = app.paste_serial
    with patch("selection.MAX_GESTURES", len(app.selection.gestures)):
        audio.with_suffix(".txt").write_text("At capacity")
        hold("Alt_L", "Super_L")
        keys("keyup", "Super_L", "keyup", "Alt_L")
        until(lambda: app.overlay.recovery == "At capacity")
        assert app.paste_serial == serial
        app.overlay.copy_recovery()
        secondary_read(None, gesture[0][-1])
        secondary_read(b"At capacity", X.CurrentTime)
    # Queue the GTK default handler's *first* conversion, then move the
    # caret on the private display before the daemon processes either event.
    generation = app.clipboard_generation
    app.clipboard.set_text("Before first conversion", -1)
    until(lambda: app.clipboard_generation > generation)
    audio.with_suffix(".txt").write_text("Finished words.")
    with subprocess.Popen([sys.executable, Path(__file__).with_name("fixture_x11_client.py"), "--gtk-entry"],
                          env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(directory / "no-bus")),
                          stdout=subprocess.PIPE, bufsize=0) as native, selectors.DefaultSelector() as ready:
        try:
            ready.register(native.stdout, selectors.EVENT_READ)
            def read_entry():
                assert ready.select(timeout=4), "GTK entry did not respond"
                return json.loads(native.stdout.readline())
            gtk_window = x.create_resource_object("window", read_entry())
            x.screen().root.change_property(app.active_atom, Xatom.WINDOW, 32, [gtk_window.id])
            gtk_window.set_input_focus(X.RevertToParent, X.CurrentTime)
            x.sync()
            serial = app.paste_serial
            events = app.events
            blocked = []
            def busy_events(*args):
                if not blocked and app.paste_serial > serial:
                    blocked.append(True)
                    assert read_entry() == ["requested", "AB", 0]
                    keys("key", "Right")
                    assert read_entry() == ["cursor", "AB", 1]
                return events(*args)
            start = len(fields)
            with patch.object(app, "events", busy_events):
                hold("Super_L", "Alt_L")
                keys("keyup", "Alt_L", "keyup", "Super_L")
                until(lambda: blocked and app.pending_backup is None)
            # Wait for GTK's fallback conversions before querying its field.
            until(lambda: any(f[2] == Xatom.STRING for f in fields[start:]))
            assert fields[start][-1] == app.selection.press_time != X.CurrentTime
            keys("key", "F12")
            assert read_entry() == ["snapshot", "AB", 1]
            assert app.overlay.recovery == "Finished words."
            assert app.overlay.status.get_text().startswith("Auto-paste paused")
            assert app.overlay.resume.get_visible()
            other_read(b"Before first conversion")
        finally:
            native.terminate()
    app.stop_worker()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        r, w = os.pipe()
        server = subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", "960x640x24",
                                   "-nolisten", "tcp"], pass_fds=[w])
        os.close(w)
        try:
            with os.fdopen(r) as display_number:
                number = display_number.readline().strip()
            assert number.isdigit()
            os.environ["DISPLAY"] = ":" + number
            with subprocess.Popen([sys.executable, Path(__file__).with_name("fixture_x11_client.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as other:
                exercise(Path(tmp), "--real-model" in sys.argv[1:], other)
        finally:
            server.terminate()
            server.wait()
