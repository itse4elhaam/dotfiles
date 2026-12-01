from array import array
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from transcribe import SpeechGate, clean, load_asr_model, read_settings, resolve_model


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


if __name__ == "__main__":
    unittest.main()
