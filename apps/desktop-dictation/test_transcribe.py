from array import array
import os
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history import DictationHistory
from priority import ScopePauseGuard, _cgroup_is_already_stopped
from transcribe import SpeechGate, clean, cpu_threads, load_asr_model, merge_settings, read_settings, resolve_model


class CleanupTests(unittest.TestCase):
    def test_invalid_preferences_leave_recognition_available(self):
        with TemporaryDirectory() as temp, redirect_stderr(StringIO()):
            path = Path(temp) / "settings.json"
            for value in ("{", '{"speechCustomWords":[{"term":"hello","aliases":null}]}'):
                path.write_text(value)
                self.assertEqual(read_settings(path), {})

    def test_longest_alias_first_with_literal_punctuation(self):
        settings = {"speechCustomWords": [
            {"term": "VS", "aliases": ["v s"]},
            {"term": "VS Code", "aliases": ["v s code"]},
            {"term": "C++", "aliases": ["see plus plus"]},
        ]}
        self.assertEqual(clean("V S CODE and see plus plus", settings), "VS Code and C++")

    def test_merge_settings_combines_custom_words_and_deduplicates_aliases(self):
        t3 = {
            "speechRemoveFillerWords": True,
            "speechCustomWords": [
                {"term": "truedevs", "aliases": ["true devs", "Trudas"]},
                {"term": "T3 Only", "aliases": ["t three only"]},
            ],
        }
        local = {
            "speechRemoveFillerWords": False,
            "speechCustomWords": [
                {"term": "TrueDevs", "aliases": ["True Devs", "ProDevs"]},
                {"term": "Local Only", "aliases": ["loc only"]},
            ],
        }
        merged = merge_settings(t3, local)
        self.assertFalse(merged["speechRemoveFillerWords"])
        self.assertEqual(
            merged["speechCustomWords"],
            [
                {"term": "TrueDevs", "aliases": ["true devs", "Trudas", "ProDevs"]},
                {"term": "T3 Only", "aliases": ["t three only"]},
                {"term": "Local Only", "aliases": ["loc only"]},
            ],
        )

    def test_tracked_vocabulary_settings_load_and_round_trip(self):
        repo_settings = Path(__file__).resolve().parents[2] / ".config/desktop-dictation/settings.json"
        settings = read_settings(repo_settings)
        words = settings.get("speechCustomWords", [])
        self.assertEqual(len(words), 69)
        for entry in words:
            term = entry["term"]
            for spelling in [term, *entry.get("aliases", [])]:
                self.assertEqual(clean(spelling, settings), term)
                self.assertEqual(clean(f"Use {spelling} today.", settings), f"Use {term} today.")

    def test_filler_boundaries_and_newlines(self):
        self.assertEqual(clean("Uh, Album\nhmm, aluminum. ммм.", {}), "Album\n aluminum.")

    def test_configured_correction_cue_is_preserved(self):
        self.assertEqual(clean("Hm, uh, fine.", {"speechCorrectionWord": "hm"}), "Hm, fine.")

    def test_filler_removal_disabled(self):
        self.assertEqual(clean("Uh, fine.", {"speechRemoveFillerWords": False}), "Uh, fine.")

    def test_numeric_repair(self):
        self.assertEqual(clean("Set it to 4.5, sorry, 7.", {}), "Set it to 7.")
        sentence = "Set it to 4 volts, sorry, 7."
        self.assertEqual(clean(sentence, {}), sentence)

    def test_resolve_model_prefers_local_then_t3_shared(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / "data"
            t3 = root / "t3"
            (data / "models").mkdir(parents=True)
            t3.mkdir()
            name = "parakeet-unified-en-0.6b-Q8_0.gguf"
            shared = t3 / name
            shared.write_bytes(b"shared")
            self.assertEqual(resolve_model(name, data_dir=data, t3_dir=t3, override_dir=""), shared)
            local = data / "models" / name
            local.write_bytes(b"local")
            self.assertEqual(resolve_model(name, data_dir=data, t3_dir=t3, override_dir=""), local)
            with self.assertRaises(FileNotFoundError):
                resolve_model("missing.gguf", data_dir=data, t3_dir=t3, override_dir="")

    def test_load_asr_model_falls_back_to_cpu_when_auto_fails(self):
        calls = []
        def fake_model(path, backend):
            calls.append(backend)
            if backend == "auto":
                raise RuntimeError("vulkan unavailable")
            return SimpleNamespace(backend="CPU", path=path)
        with redirect_stderr(StringIO()):
            loaded = load_asr_model(fake_model, Path("model.gguf"), "auto")
        self.assertEqual(calls, ["auto", "cpu"])
        self.assertEqual(loaded.backend, "CPU")

    def test_speech_gate_onset_prefill_and_final_flush(self):
        class FakeVad:
            def __init__(self, probs):
                self.probs = probs
            def stream_reset(self):
                pass
            def stream_feed(self, pcm):
                return SimpleNamespace(probs=self.probs)
            def stream_flush(self):
                return SimpleNamespace(probs=[])

        gate = SpeechGate(FakeVad([0.1, 0.1, 0.4, 0.5]), frame_samples=512)
        samples = array("f", [float(i) for i in range(4 * 512)])
        out = gate.filter(samples)
        self.assertEqual(len(out), 4 * 512)
        self.assertEqual(out[0], 0.0)
        self.assertEqual(out[-1], float(4 * 512 - 1))

        gate_short = SpeechGate(FakeVad([0.1, 0.4]), frame_samples=512)
        short = array("f", [1.0] * (2 * 512))
        self.assertEqual(len(gate_short.filter(short)), 0)
        self.assertEqual(len(gate_short.filter(array("f"), final=True)), 2 * 512)

    def test_cpu_threads_uses_all_physical_cores_without_cap(self):
        # 10 physical cores (20 logical CPUs) should not be capped at 6.
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OMP_NUM_THREADS", None)
            with patch("os.sched_getaffinity", return_value=set(range(20))):
                def fake_read_text(self):
                    cpu = int(self.parent.parent.name.removeprefix("cpu"))
                    core = cpu // 2
                    return f"{core * 2},{core * 2 + 1}\n"
                with patch.object(Path, "read_text", fake_read_text):
                    self.assertEqual(cpu_threads(), 10)


class ScopePauseGuardTests(unittest.TestCase):
    def _make_runner(self, units_output, cgroups, calls, fail_units=()):
        def fake_run(cmd, timeout=2.0):
            calls.append(cmd)
            if "list-units" in cmd:
                return SimpleNamespace(returncode=0, stdout=units_output, stderr="")
            if "show" in cmd:
                unit = cmd[-1]
                return SimpleNamespace(returncode=0, stdout=cgroups.get(unit, "") + "\n", stderr="")
            if "kill" in cmd:
                unit = cmd[-1]
                rc = 1 if unit in fail_units else 0
                return SimpleNamespace(returncode=rc, stdout="", stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="unexpected")
        return fake_run

    def test_normal_pause_and_resume_skips_already_stopped_scopes(self):
        calls = []
        units_out = (
            "capped-heavy-a-1.scope loaded active running ffmpeg\n"
            "capped-heavy-b-2.scope loaded active running nightwatch-paused\n"
        )
        cgroups = {
            "capped-heavy-a-1.scope": "/user.slice/capped-heavy-a-1.scope",
            "capped-heavy-b-2.scope": "/user.slice/capped-heavy-b-2.scope",
        }
        guard = ScopePauseGuard(
            max_pause_seconds=15.0,
            run_cmd=self._make_runner(units_out, cgroups, calls),
            is_stopped=lambda cg: "heavy-b" in cg,
        )
        paused = guard.pause()
        self.assertEqual(paused, ["capped-heavy-a-1.scope"])
        self.assertEqual(guard.paused_units, ["capped-heavy-a-1.scope"])

        resumed = guard.resume()
        self.assertEqual(resumed, ["capped-heavy-a-1.scope"])
        self.assertEqual(guard.paused_units, [])
        # Idempotent second resume does nothing.
        self.assertEqual(guard.resume(), [])

        sigstop_units = [c[-1] for c in calls if "--signal=SIGSTOP" in c]
        sigcont_units = [c[-1] for c in calls if "--signal=SIGCONT" in c]
        self.assertEqual(sigstop_units, ["capped-heavy-a-1.scope"])
        self.assertEqual(sigcont_units, ["capped-heavy-a-1.scope"])

    def test_context_manager_resumes_on_exception(self):
        calls = []
        units_out = "capped-heavy-a-1.scope loaded active running ffmpeg\n"
        guard = ScopePauseGuard(
            max_pause_seconds=15.0,
            run_cmd=self._make_runner(units_out, {}, calls),
            is_stopped=lambda cg: False,
        )
        with self.assertRaises(RuntimeError):
            with guard:
                self.assertEqual(guard.paused_units, ["capped-heavy-a-1.scope"])
                raise RuntimeError("transcription failed")
        self.assertEqual(guard.paused_units, [])
        self.assertEqual([c[-1] for c in calls if "--signal=SIGCONT" in c], ["capped-heavy-a-1.scope"])

    def test_watchdog_timeout_auto_resumes(self):
        calls = []
        units_out = "capped-heavy-a-1.scope loaded active running ffmpeg\n"
        guard = ScopePauseGuard(
            max_pause_seconds=0.05,
            run_cmd=self._make_runner(units_out, {}, calls),
            is_stopped=lambda cg: False,
        )
        guard.pause()
        self.assertEqual(guard.paused_units, ["capped-heavy-a-1.scope"])
        deadline = time.monotonic() + 1.0
        while guard.paused_units and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(guard.paused_units, [])
        self.assertEqual([c[-1] for c in calls if "--signal=SIGCONT" in c], ["capped-heavy-a-1.scope"])

    def test_cgroup_stopped_detection_proc_state_and_freeze(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            cg_root = root / "cgroup"
            proc_root = root / "proc"
            cg_dir = cg_root / "user.slice" / "capped-a.scope"
            cg_dir.mkdir(parents=True)
            (cg_dir / "cgroup.procs").write_text("1234\n")
            (proc_root / "1234").mkdir(parents=True)
            (proc_root / "1234" / "status").write_text("Name:\tffmpeg\nState:\tS (sleeping)\n")
            self.assertFalse(_cgroup_is_already_stopped("/user.slice/capped-a.scope", cg_root, proc_root))

            (proc_root / "1234" / "status").write_text("Name:\tffmpeg\nState:\tT (stopped)\n")
            self.assertTrue(_cgroup_is_already_stopped("/user.slice/capped-a.scope", cg_root, proc_root))

            (proc_root / "1234" / "status").write_text("Name:\tffmpeg\nState:\tR (running)\n")
            (cg_dir / "cgroup.freeze").write_text("1\n")
            self.assertTrue(_cgroup_is_already_stopped("/user.slice/capped-a.scope", cg_root, proc_root))


class DictationHistoryTests(unittest.TestCase):
    def test_records_caps_at_100_and_prunes_weekly(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "history.json"
            history = DictationHistory(path=path, max_entries=100, retention_seconds=7 * 86400)
            base = 1_700_000_000.0
            # Entry older than 7 days should be pruned once newer entries are recorded.
            history.record("Stale prompt", app="chrome", outcome="pasted", now=base - 8 * 86400)
            for i in range(105):
                history.record(f"Prompt {i}", app="t3", outcome="pasted", now=base + i)
            entries = history.load(now=base + 200)
            self.assertEqual(len(entries), 100)
            self.assertEqual(entries[0]["text"], "Prompt 104")
            self.assertEqual(entries[-1]["text"], "Prompt 5")
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

            # Fast-forward 8 days: weekly prune removes all expired entries.
            removed = history.prune(now=base + 200 + 8 * 86400)
            self.assertEqual(removed, 100)
            self.assertEqual(history.load(now=base + 200 + 8 * 86400), [])

    def test_ignores_empty_and_recovers_from_corrupt_json(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "history.json"
            path.write_text("{corrupt", encoding="utf-8")
            history = DictationHistory(path=path)
            self.assertEqual(history.load(), [])
            self.assertIsNone(history.record("   "))
            entry = history.record("Valid prompt", app="ghostty", outcome="recovery")
            self.assertIsNotNone(entry)
            self.assertEqual([e["text"] for e in history.load()], ["Valid prompt"])


class AutoCloseVerificationTests(unittest.TestCase):
    def _make_overlay_stub(self, copy_result=True):
        import overlay
        calls = []
        status = SimpleNamespace(text="", set_text=lambda value: setattr(status, "text", value))
        stub = SimpleNamespace(
            pending=[],
            confirmed_card=None,
            recovery=None,
            status=status,
            copy_text=lambda text: calls.append(("copy", text)) or copy_result,
            next_recovery=lambda: calls.append(("next_recovery", None)),
            show_recovery=lambda auto_hide=True: calls.append(("show_recovery", auto_hide)),
            message=lambda text, duration: calls.append(("message", text, duration)),
        )
        return overlay.Overlay, stub, calls

    def test_verified_paste_auto_closes_while_preserving_recall(self):
        Overlay, stub, calls = self._make_overlay_stub()
        Overlay.recover_confirmed(stub, "Hello world", show=True, auto_close=True)
        self.assertEqual(stub.pending, [])
        self.assertEqual(stub.confirmed_card, ("Hello world", "Sent to app"))
        self.assertEqual(calls, [("next_recovery", None)])

    def test_unverified_paste_keeps_card_visible_without_pausing(self):
        Overlay, stub, calls = self._make_overlay_stub()
        Overlay.recover_confirmed(stub, "Hello world", show=True, auto_close=False)
        self.assertEqual(stub.pending, [("Hello world", "Sent to app")])
        self.assertEqual(calls, [("show_recovery", True)])

    def test_copy_only_closes_when_clipboard_is_verified(self):
        Overlay, stub, calls = self._make_overlay_stub(copy_result=False)
        card = ("Important prompt", "Ready to copy")
        stub.pending.append(card)
        stub.recovery = card[0]
        Overlay.copy_recovery(stub)
        self.assertEqual(stub.pending, [card])
        self.assertEqual(stub.status.text, "Copy unverified · try again")
        self.assertEqual(calls, [("copy", "Important prompt")])

        stub.copy_text = lambda text: True
        Overlay.copy_recovery(stub)
        self.assertEqual(stub.pending, [])
        self.assertEqual(calls[-1], ("next_recovery", None))

    def test_overlay_and_dictation_have_no_pause_or_resume_machinery(self):
        import dictate
        import overlay

        for attr in ("late_read", "resume_paste", "client_resumed"):
            self.assertFalse(hasattr(overlay.Overlay, attr), f"Unexpected Overlay.{attr}")
        for attr in (
            "hold_blocked",
            "watch_guarded_windows",
            "watch_resume_shortcut",
            "replay_resume_shortcut",
            "release_resume_shortcuts",
            "resume_client",
            "resume_from_card",
        ):
            self.assertFalse(hasattr(dictate.Dictation, attr), f"Unexpected Dictation.{attr}")

        Overlay, stub, calls = self._make_overlay_stub()
        Overlay.recover(stub, "Needs copy", show=True)
        self.assertEqual(stub.pending, [("Needs copy", "Ready to copy")])
        stub.pending.clear()
        Overlay.recall(stub)
        self.assertEqual(calls[-1], ("message", "No recent transcript", 1800))

    def test_retarget_updates_target_client_and_paste_keys_for_new_focus(self):
        import dictate
        from Xlib import XK

        windows = {
            100: SimpleNamespace(get_wm_class=lambda: ("google-chrome", "Google-chrome")),
            200: SimpleNamespace(get_wm_class=lambda: ("ghostty", "Ghostty")),
        }
        clients = {
            100: ("process", 10, 1000),
            101: ("process", 10, 1000),
            200: ("process", 20, 2000),
            201: ("process", 20, 2000),
        }
        app = SimpleNamespace(
            x=SimpleNamespace(
                create_resource_object=lambda kind, xid: windows[xid],
                get_selection_owner=lambda atom: 0,
                pending_events=lambda: 0,
            ),
            selection=SimpleNamespace(
                atom=1,
                client_id=lambda xid: clients[xid],
            ),
            clipboard_generation=0,
            lock_masks={0},
            focus=lambda: (200, 201),
            focus_inside=lambda active, focused: (active, focused) in ((100, 101), (200, 201)),
            keyboard_available=lambda: True,
        )
        rec = SimpleNamespace(
            unsafe=False,
            target=(100, 101),
            client=clients[100],
            app_name="Google-chrome",
            paste_keys=(XK.XK_Control_L, XK.XK_v),
            clipboard_generation=0,
            clipboard_owner=0,
            backup=SimpleNamespace(ready=True),
        )
        new_client = dictate.Dictation.retarget(app, rec, app.focus())
        self.assertEqual(new_client, clients[200])
        self.assertEqual(rec.target, (200, 201))
        self.assertEqual(rec.app_name, "Ghostty")
        self.assertEqual(rec.paste_keys, (XK.XK_Control_L, XK.XK_Shift_L, XK.XK_v))
        self.assertIsNone(dictate.Dictation.paste_blocked_reason(app, rec, 0))


class AlwaysAutoPasteTests(unittest.TestCase):
    def _make_fake_x(self):
        from Xlib import X, XK

        atoms = {}
        owner = {"clipboard": X.NONE}
        sent_events = []
        key_grabs = []
        events_queue = []

        def intern_atom(name):
            return atoms.setdefault(name, 100 + len(atoms))

        class FakeWindow:
            def __init__(self, wid, wm_class=("google-chrome", "Google-chrome"), parent=None):
                self.id = wid
                self._wm_class = wm_class
                self._parent = parent
                self.props = {}
                self.notified = []
                self.event_mask = 0

            def __resource__(self):
                return self.id

            __window__ = __drawable__ = __resource__

            def create_window(self, *args, **kwargs):
                return FakeWindow(9000, wm_class=(), parent=self)

            def set_selection_owner(self, atom, ts):
                owner["clipboard"] = self

            def get_wm_class(self):
                return self._wm_class

            def change_attributes(self, event_mask=0, onerror=None):
                self.event_mask = event_mask

            def xinput_select_events(self, events):
                pass

            def query_pointer(self):
                return SimpleNamespace(mask=0, child=0)

            def query_tree(self):
                return SimpleNamespace(parent=self._parent or self)

            def grab_key(self, key, mask, *args, **kwargs):
                key_grabs.append(("grab", self.id, key, mask))

            def ungrab_key(self, key, mask, *args, **kwargs):
                key_grabs.append(("ungrab", self.id, key, mask))

            def send_event(self, ev, *args, **kwargs):
                sent_events.append((self.id, ev))
                self.notified.append(ev)

            def change_property(self, prop, prop_type, bits, data, mode=None):
                if mode == X.PropModeAppend and prop in self.props:
                    prev_type, prev_bits, prev_data = self.props[prop]
                    self.props[prop] = (prev_type, prev_bits, prev_data + data)
                else:
                    self.props[prop] = (prop_type, bits, data)

        root = FakeWindow(1, wm_class=())
        app_window = FakeWindow(200, wm_class=("google-chrome", "Google-chrome"), parent=root)
        windows = {1: root, 200: app_window}
        keymap = {
            XK.XK_Control_L: 37,
            XK.XK_Shift_L: 50,
            XK.XK_v: 55,
        }

        class FakeDisplay:
            def __init__(self):
                self.display = SimpleNamespace(info=SimpleNamespace(resource_id_mask=0x1fffff))

            def query_extension(self, name):
                return None

            def intern_atom(self, name):
                return intern_atom(name)

            def screen(self):
                return SimpleNamespace(root=root)

            def get_selection_owner(self, atom):
                return owner["clipboard"]

            def grab_server(self):
                pass

            def ungrab_server(self):
                pass

            def sync(self):
                pass

            def flush(self):
                pass

            def pending_events(self):
                return len(events_queue)

            def next_event(self):
                return events_queue.pop(0)

            def create_resource_object(self, kind, wid):
                return windows.setdefault(wid, FakeWindow(wid, parent=root))

            def keysym_to_keycode(self, sym):
                return keymap.get(sym, 99)

            def keycode_to_keysym(self, code, index):
                for sym, kcode in keymap.items():
                    if kcode == code:
                        return sym
                return 0

        fake_x = FakeDisplay()
        return fake_x, root, app_window, owner, sent_events, key_grabs, events_queue

    def test_selection_put_back_and_copy_never_block_future_current_time_reads(self):
        from selection import TextSelection
        from Xlib import X

        fake_x, _, app_window, owner, _, _, _ = self._make_fake_x()
        sel = TextSelection(fake_x)
        self.assertFalse(hasattr(sel, "guarded_reads"))

        client = ("process", 4242, 999)
        backup = SimpleNamespace(ready=True, values={sel.utf8: (sel.utf8, 8, b"Original")})
        self.assertTrue(sel.claim("Dictated text", 1001, client, backup, lambda untagged: None))
        sel.dispatch(1001)

        # Simulate interruption/timeout restoring the previous clipboard.
        sel.put_back(backup)
        self.assertEqual(owner["clipboard"], sel.window)

        # A stale request carrying the old paste timestamp is still refused.
        stale_req = SimpleNamespace(
            selection=sel.atom, target=sel.utf8, property=555, time=1001, requestor=app_window
        )
        sel.serve(stale_req, client=client)
        self.assertEqual(app_window.notified[-1].property, X.NONE)

        # A queued CurrentTime request in an interrupted batch is refused once.
        queued_req = SimpleNamespace(
            selection=sel.atom, target=sel.utf8, property=556, time=X.CurrentTime, requestor=app_window
        )
        sel.serve(queued_req, client=client, interrupted_client=client)
        self.assertEqual(app_window.notified[-1].property, X.NONE)

        # Immediately afterward, normal CurrentTime reads from the same client succeed.
        fresh_req = SimpleNamespace(
            selection=sel.atom, target=sel.utf8, property=557, time=X.CurrentTime, requestor=app_window
        )
        sel.serve(fresh_req, client=client)
        self.assertEqual(app_window.notified[-1].property, 557)
        self.assertEqual(app_window.props[557][2], b"Original")

        # Explicit Copy serves the copied transcript immediately to the same client
        # while still refusing old gesture timestamps.
        self.assertTrue(sel.copy("Recovered text", 2002))
        sel.serve(stale_req, client=client)
        self.assertEqual(app_window.notified[-1].property, X.NONE)
        copy_req = SimpleNamespace(
            selection=sel.atom, target=sel.utf8, property=558, time=X.CurrentTime, requestor=app_window
        )
        sel.serve(copy_req, client=client)
        self.assertEqual(app_window.notified[-1].property, 558)
        self.assertEqual(app_window.props[558][2], b"Recovered text")

    def test_timeout_navigation_and_delayed_read_never_pause_subsequent_auto_paste(self):
        import dictate
        from selection import TextSelection
        from Xlib import X, XK

        fake_x, root, app_window, owner, sent_events, _, events_queue = self._make_fake_x()
        sel = TextSelection(fake_x)
        client = ("process", 777, 12345)
        sel.client_id = lambda wid: client

        scheduled = []
        overlay_events = []
        history_events = []
        fake_overlay = SimpleNamespace(
            status=SimpleNamespace(set_text=lambda value: overlay_events.append(("status", value))),
            get_window=lambda: object(),
            message=lambda text, duration=None, status="Dictation": overlay_events.append(("message", status, text)),
            recover=lambda text, incomplete=False, show=True, reason=None: overlay_events.append(
                ("recover", text, reason)
            ),
            recover_confirmed=lambda text, show=True, auto_close=False: overlay_events.append(
                ("confirmed", text, auto_close)
            ),
        )

        app = object.__new__(dictate.Dictation)
        app.x = fake_x
        app.root = root
        app.active_atom = fake_x.intern_atom("_NET_ACTIVE_WINDOW")
        app.alt = 64
        app.supers = {133}
        app.controls = {37}
        app.shifts = {50}
        app.chord = {64, 133}
        app.paste_modifiers = set()
        app.paste_shift_states = set()
        app.finish_manual_paste = None
        app.overlay = fake_overlay
        app.glow = SimpleNamespace(stop=lambda: None)
        app.recording = None
        app.idle_since = 0.0
        app.pending_backup = None
        app.paste_target = None
        app.expire_pending = None
        app.lock_generation = 0
        app.hold_serial = 0
        app.pending_read = None
        app.paste_serial = 0
        app.event_idle = None
        app.replay_deadline = 0.0
        app.selection = sel
        app.clipboard_generation = 0
        app.locked = False
        app.lock_masks = {0}
        app.v_key = 55
        app.xi = 131
        app.focus = lambda: (app_window.id, app_window.id)
        app.focus_inside = lambda active, focused: active == app_window.id and focused == app_window.id
        app.keyboard_available = lambda: True
        app.watch_input = lambda mask: None
        app.record_history = lambda text, app="", outcome="pasted": history_events.append((text, app, outcome))

        def make_recording():
            app.hold_serial += 1
            backup = SimpleNamespace(ready=True, values={sel.utf8: (sel.utf8, 8, b"Original")})
            owner["clipboard"] = sel.window
            sel.saved = backup.values
            rec = SimpleNamespace(
                cancelled=False,
                released=time.monotonic() - 0.1,
                unsafe=False,
                target=(app_window.id, app_window.id),
                client=client,
                app_name="Google-chrome",
                paste_keys=(XK.XK_Control_L, XK.XK_v),
                clipboard_generation=app.clipboard_generation,
                clipboard_owner=sel.window,
                backup=backup,
                close=lambda: None,
            )
            app.recording = rec
            return rec

        timestamps = iter([1000, 2000, 3000, 4000, 5000])
        fake_glib = SimpleNamespace(
            timeout_add=lambda ms, fn, *args: scheduled.append((ms, fn, args)) or len(scheduled),
            idle_add=lambda fn, *args: scheduled.append((0, fn, args)) or len(scheduled),
            source_remove=lambda sid: None,
        )

        with patch.object(dictate, "GLib", fake_glib), \
                patch.object(dictate.GdkX11, "x11_get_server_time", lambda _win: next(timestamps)), \
                patch.object(dictate.time, "sleep", lambda _s: None):
            def paste_key_count():
                return sum(1 for _, ev in sent_events if ev.type in (X.KeyPress, X.KeyRelease))

            # 1) Unread timeout: app never reads paste -> recovery card, NOT paused.
            make_recording()
            app.commit("First dictation")
            self.assertEqual(app.paste_serial, 1)
            self.assertEqual(paste_key_count(), 2)
            # Simulate an expired queued CurrentTime read arriving after deadline.
            app.replay_deadline = time.monotonic() - 1.0
            expired_req = SimpleNamespace(
                type=X.SelectionRequest,
                selection=sel.atom,
                target=sel.utf8,
                property=701,
                time=X.CurrentTime,
                requestor=app_window,
            )
            events_queue.append(expired_req)
            app.events()
            self.assertEqual(app_window.notified[-1].property, X.NONE)
            self.assertIsNone(app.pending_backup)
            self.assertEqual(overlay_events[-1], ("recover", "First dictation", "App didn’t read the paste"))

            # 2) Immediately dictate again in the SAME app: must still auto-paste!
            make_recording()
            app.commit("Second dictation")
            self.assertEqual(app.paste_serial, 2)
            self.assertEqual(paste_key_count(), 4)
            # App reads untagged (like Chrome), user presses Enter (navigation), quiet timer fires.
            read_req = SimpleNamespace(
                type=X.SelectionRequest,
                selection=sel.atom,
                target=sel.utf8,
                property=702,
                time=X.CurrentTime,
                requestor=app_window,
            )
            events_queue.append(read_req)
            app.events()
            self.assertEqual(app_window.props[702][2], b"Second dictation")
            app.pending_read = "navigation"
            _, settle_fn, settle_args = scheduled[-1]
            settle_fn(*settle_args)
            self.assertIsNone(app.pending_backup)
            self.assertEqual(overlay_events[-1], ("confirmed", "Second dictation", False))

            # 3) Immediately dictate a third time after navigation: must still auto-paste!
            make_recording()
            app.commit("Third dictation")
            self.assertEqual(app.paste_serial, 3)
            # App reads untagged, user types, then app sends a delayed read -> interrupted once.
            read_req2 = SimpleNamespace(
                type=X.SelectionRequest,
                selection=sel.atom,
                target=sel.utf8,
                property=703,
                time=X.CurrentTime,
                requestor=app_window,
            )
            events_queue.append(read_req2)
            app.events()
            app.pending_read = "typing"
            delayed_req = SimpleNamespace(
                type=X.SelectionRequest,
                selection=sel.atom,
                target=sel.utf8,
                property=704,
                time=X.CurrentTime,
                requestor=app_window,
            )
            events_queue.append(delayed_req)
            app.events()
            self.assertEqual(app_window.notified[-1].property, X.NONE)
            self.assertEqual(overlay_events[-1], ("recover", "Third dictation", None))

            # 4) Immediately dictate a fourth time after delayed-read interruption:
            # must still auto-paste and auto-close cleanly on verified paste!
            make_recording()
            app.commit("Fourth dictation")
            self.assertEqual(app.paste_serial, 4)
            tagged_req = SimpleNamespace(
                type=X.SelectionRequest,
                selection=sel.atom,
                target=sel.utf8,
                property=705,
                time=sel.press_time,
                requestor=app_window,
            )
            events_queue.append(tagged_req)
            app.events()
            self.assertEqual(app_window.props[705][2], b"Fourth dictation")
            _, settle_fn, settle_args = scheduled[-1]
            settle_fn(*settle_args)
            self.assertIsNone(app.pending_backup)
            self.assertEqual(overlay_events[-1], ("confirmed", "Fourth dictation", True))
            self.assertEqual(
                [outcome for _, _, outcome in history_events],
                ["recovery", "pasted", "recovery", "pasted"],
            )


class FocusShiftPasteTests(unittest.TestCase):
    def test_is_chrome_includes_edge_and_chromium_browsers(self):
        import dictate

        for wm_class in (
            ("google-chrome", "Google-chrome"),
            ("chromium", "Chromium"),
            ("microsoft-edge", "Microsoft-edge"),
            ("crx__hnpfjngllnobngcgfapefoaidbinmjnm", "Microsoft-edge"),
            ("brave-browser", "Brave-browser"),
            ("vivaldi-stable", "Vivaldi-stable"),
        ):
            self.assertTrue(dictate.is_chrome(wm_class), wm_class)
        for wm_class in (
            ("ghostty", "Ghostty"),
            ("Navigator", "firefox"),
            ("com.t3tools.t3code", "com.t3tools.T3Code"),
        ):
            self.assertFalse(dictate.is_chrome(wm_class), wm_class)

    def test_has_blocking_pending_events_filters_benign_events(self):
        import struct
        import dictate
        from Xlib import X
        from Xlib.ext import xinput

        def make_raw_event(evtype, keycode):
            return SimpleNamespace(
                type=35,  # X11 GenericEvent
                extension=131,
                evtype=evtype,
                data=b"\x00" * 6 + struct.pack("=I", keycode),
            )

        def make_app(queue):
            return SimpleNamespace(
                xi=131,
                chord={64, 133, 134},
                x=SimpleNamespace(
                    pending_events=lambda: len(queue),
                    display=SimpleNamespace(event_queue=queue),
                ),
            )

        self.assertFalse(dictate.Dictation.has_blocking_pending_events(make_app([])))
        self.assertFalse(
            dictate.Dictation.has_blocking_pending_events(
                make_app([SimpleNamespace(type=X.KeyRelease, detail=64)])
            )
        )
        self.assertFalse(
            dictate.Dictation.has_blocking_pending_events(
                make_app([make_raw_event(xinput.RawKeyRelease, 133)])
            )
        )
        self.assertFalse(
            dictate.Dictation.has_blocking_pending_events(
                make_app([SimpleNamespace(type=X.FocusOut, mode=X.NotifyGrab)])
            )
        )
        self.assertFalse(
            dictate.Dictation.has_blocking_pending_events(
                make_app([SimpleNamespace(type=X.FocusIn, mode=X.NotifyUngrab)])
            )
        )
        # Blocking events must still fail closed.
        self.assertTrue(
            dictate.Dictation.has_blocking_pending_events(
                make_app([make_raw_event(xinput.RawKeyPress, 23)])
            )
        )
        self.assertTrue(
            dictate.Dictation.has_blocking_pending_events(
                make_app([make_raw_event(xinput.RawKeyRelease, 23)])
            )
        )
        self.assertTrue(
            dictate.Dictation.has_blocking_pending_events(
                make_app([SimpleNamespace(type=X.FocusOut, mode=X.NotifyNormal)])
            )
        )
        self.assertTrue(
            dictate.Dictation.has_blocking_pending_events(
                make_app([SimpleNamespace(type=X.PropertyNotify, atom=1)])
            )
        )
        # Minimal mock without event_queue fails closed when pending_events() > 0.
        opaque_app = SimpleNamespace(x=SimpleNamespace(pending_events=lambda: 1))
        self.assertTrue(dictate.Dictation.has_blocking_pending_events(opaque_app))

    def test_paste_blocked_reason_allows_benign_chord_release_in_queue(self):
        import struct
        import dictate
        from Xlib import X, XK
        from Xlib.ext import xinput

        client = ("process", 42, 4200)
        benign_queue = [
            SimpleNamespace(
                type=35,  # X11 GenericEvent
                extension=131,
                evtype=xinput.RawKeyRelease,
                data=b"\x00" * 6 + struct.pack("=I", 64),
            ),
            SimpleNamespace(type=X.FocusOut, mode=X.NotifyGrab),
        ]
        app = SimpleNamespace(
            xi=131,
            chord={64, 133},
            x=SimpleNamespace(
                pending_events=lambda: len(benign_queue),
                display=SimpleNamespace(event_queue=benign_queue),
                get_selection_owner=lambda atom: 0,
            ),
            selection=SimpleNamespace(atom=1, client_id=lambda xid: client),
            clipboard_generation=0,
            lock_masks={0},
            focus=lambda: (100, 101),
            focus_inside=lambda active, focused: (active, focused) == (100, 101),
            keyboard_available=lambda: True,
        )
        rec = SimpleNamespace(
            unsafe=False,
            target=(100, 101),
            client=client,
            app_name="Microsoft-edge",
            paste_keys=(XK.XK_Control_L, XK.XK_v),
            clipboard_generation=0,
            clipboard_owner=0,
            backup=SimpleNamespace(ready=True),
        )
        self.assertIsNone(dictate.Dictation.paste_blocked_reason(app, rec, 0))

        benign_queue.append(
            SimpleNamespace(
                type=35,  # X11 GenericEvent
                extension=131,
                evtype=xinput.RawKeyPress,
                data=b"\x00" * 6 + struct.pack("=I", 23),
            )
        )
        self.assertEqual(
            dictate.Dictation.paste_blocked_reason(app, rec, 0),
            "Desktop changed during dictation",
        )

    def test_events_ignores_focus_out_notify_inferior(self):
        import dictate
        from Xlib import X

        interrupted = []
        queue = [
            SimpleNamespace(
                type=X.FocusOut,
                mode=X.NotifyNormal,
                detail=X.NotifyInferior,
                window=SimpleNamespace(id=101),
            )
        ]

        class FakeX:
            def pending_events(self):
                return len(queue)

            def next_event(self):
                return queue.pop(0)

        app = SimpleNamespace(
            x=FakeX(),
            xi=131,
            paste_target=(100, 101),
            active_atom=999,
            selection=SimpleNamespace(recipient=None, replay=None, gestures={}, press_time=None),
            recording=None,
            v_key=55,
            root=object(),
            chord={64, 133},
            event_idle=None,
            redirect_paste=lambda: interrupted.append("redirect"),
        )
        dictate.Dictation.events(app)
        self.assertEqual(interrupted, [])

        # A real FocusOut (NotifyAncestor/NotifyNonlinear) must still redirect.
        queue.append(
            SimpleNamespace(
                type=X.FocusOut,
                mode=X.NotifyNormal,
                detail=X.NotifyAncestor,
                window=SimpleNamespace(id=101),
            )
        )
        dictate.Dictation.events(app)
        self.assertEqual(interrupted, ["redirect"])


if __name__ == "__main__":
    unittest.main()
