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
            paused_clients={},
            recovery=None,
            status=status,
            copy_text=lambda text: calls.append(("copy", text)) or copy_result,
            next_recovery=lambda: calls.append(("next_recovery", None)),
            show_recovery=lambda: calls.append(("show_recovery", None)),
        )
        return overlay.Overlay, stub, calls

    def test_verified_paste_auto_closes_while_preserving_recall(self):
        Overlay, stub, calls = self._make_overlay_stub()
        Overlay.recover_confirmed(stub, "Hello world", show=True, client=None, auto_close=True)
        self.assertEqual(stub.pending, [])
        self.assertEqual(stub.confirmed_card, ("Hello world", "Sent to app", None))
        self.assertEqual(calls, [("next_recovery", None)])

    def test_paused_client_paste_does_not_auto_close(self):
        Overlay, stub, calls = self._make_overlay_stub()
        client = ("process", 123, 456)
        Overlay.recover_confirmed(stub, "Hello world", show=True, client=client, auto_close=True)
        self.assertEqual(len(stub.pending), 1)
        self.assertEqual(calls, [("show_recovery", None)])

    def test_copy_only_closes_when_clipboard_is_verified(self):
        Overlay, stub, calls = self._make_overlay_stub(copy_result=False)
        card = ("Important prompt", "Ready to copy", None)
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
            hold_blocked=lambda client: False,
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


if __name__ == "__main__":
    unittest.main()
