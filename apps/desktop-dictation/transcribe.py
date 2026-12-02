#!/usr/bin/python3
"""Warm native speech worker. One line per command or base64 s16le audio block."""
from array import array
import base64
from collections import deque
import json
import os
from pathlib import Path
import re
import sys

DATA = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "desktop-dictation"
T3_USERDATA = Path.home() / ".t3/userdata"
T3_MODELS = T3_USERDATA / "speech/models"
T3_CLIENT_SETTINGS = T3_USERDATA / "client-settings.json"
CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "desktop-dictation/settings.json"
FILLERS = "uh uhm umm uhh uhhh ehh ehm ahm hmm hm mmm хм ммм um ah eh".split()
REPAIR = re.compile(
    r"^((?:set|make|change) (?:it|that)(?: to)? )\d+(?:\.\d+)?,\s*"
    r"(?:sorry|I mean|make that),\s*(\d+(?:\.\d+)?)([.!]?)$", re.I)


def whole(words):
    return r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + r")(?!\w)"

def read_settings(path):
    try:
        settings = json.loads(path.read_text())
        if not isinstance(settings, dict):
            raise ValueError("expected a JSON object")
        words = settings.get("speechCustomWords", [])
        if not isinstance(words, list):
            raise ValueError("speechCustomWords must be a list")
        for word in words:
            if not isinstance(word, dict) or not isinstance(word.get("term"), str):
                raise ValueError("each dictionary entry needs a term")
            aliases = word.get("aliases", [])
            if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
                raise ValueError("each alias must be a string")
        if not isinstance(settings.get("speechCorrectionWord", ""), str):
            raise ValueError("speechCorrectionWord must be a string")
        return settings
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        print(f"Using default dictation settings ({path}: {error})", file=sys.stderr)
        return {}


def merge_custom_words(*word_lists):
    merged = {}
    order = []
    for words in word_lists:
        for word in words or ():
            term = word["term"]
            key = term.casefold()
            if key not in merged:
                order.append(key)
                merged[key] = {"term": term, "aliases": [], "_seen": set()}
            else:
                merged[key]["term"] = term
            entry = merged[key]
            for alias in word.get("aliases", []):
                alias_key = alias.casefold()
                if alias_key not in entry["_seen"]:
                    entry["_seen"].add(alias_key)
                    entry["aliases"].append(alias)
    return [{"term": merged[key]["term"], "aliases": merged[key]["aliases"]} for key in order]


def merge_settings(base, override):
    merged = {**base, **override}
    if "speechCustomWords" in base or "speechCustomWords" in override:
        merged["speechCustomWords"] = merge_custom_words(
            base.get("speechCustomWords", []),
            override.get("speechCustomWords", []),
        )
    return merged


def clean(text, settings):
    spellings = {}
    for word in settings.get("speechCustomWords", []):
        term = word["term"]
        for spelling in [term, *word.get("aliases", [])]:
            if term and spelling:
                spellings[spelling.casefold()] = term
    if spellings:
        text = re.sub(whole(spellings), lambda m: spellings.get(m[0].casefold(), m[0]), text, flags=re.I)
    if settings.get("speechRemoveFillerWords", True):
        cue = settings.get("speechCorrectionWord", "").strip()
        pattern = (f"({whole([cue])})|" if cue else "") + whole(FILLERS) + r"[,.]?"
        text = re.sub(pattern, lambda m: m[0] if m.lastindex else "", text, flags=re.I)
    text = REPAIR.sub(r"\1\2\3", text.strip())
    return re.sub(r"[^\S\r\n]+", " ", text).strip()


class SpeechGate:
    """Match T3 Code's Silero VAD streaming gate: 450 ms prefill, 60 ms onset, 1.65 s tail."""
    def __init__(self, vad, frame_samples):
        self.vad = vad
        self.vad.stream_reset()
        self.frame_samples = frame_samples
        self.pending = array("f")
        # Ceil(ms * 16 / frame_samples) matches T3 Code's createSpeechAudio() at 16 kHz.
        self.prefill = (450 * 16 + frame_samples - 1) // frame_samples
        self.onset = (60 * 16 + frame_samples - 1) // frame_samples
        self.trailing_frames = (1650 * 16 + frame_samples - 1) // frame_samples
        self.before = deque(maxlen=self.prefill + self.onset)
        self.in_speech = False
        self.onset_count = 0
        self.tail = 0

    def filter(self, pcm, final=False):
        self.pending.extend(pcm)
        probabilities = self.vad.stream_feed(pcm).probs if pcm else []
        if final:
            probabilities = list(probabilities) + list(self.vad.stream_flush().probs)
        output = array("f")
        offset = 0
        for probability in probabilities:
            frame = self.pending[offset:offset + self.frame_samples]
            offset += len(frame)
            voiced = probability > 0.3
            if not self.in_speech and voiced:
                self.before.append(frame)
                self.onset_count += 1
                if self.onset_count >= self.onset:
                    self.in_speech = True
                    self.tail = self.trailing_frames
                    self.onset_count = 0
                    for previous in self.before:
                        output.extend(previous)
                    self.before.clear()
            elif self.in_speech and voiced:
                self.tail = self.trailing_frames
                output.extend(frame)
            elif self.in_speech and self.tail:
                self.tail -= 1
                output.extend(frame)
            else:
                self.in_speech = False
                self.onset_count = 0
                self.before.append(frame)
        if final and self.onset_count > 0:
            for previous in self.before:
                output.extend(previous)
            self.before.clear()
            self.onset_count = 0
        del self.pending[:offset]
        return output


def emit(kind, text):
    print(json.dumps({"type": kind, "text": text}), flush=True)


def resolve_model(name, data_dir=None, t3_dir=None, override_dir=None):
    override = override_dir if override_dir is not None else os.getenv("DESKTOP_DICTATION_MODELS_DIR")
    candidates = []
    if override:
        candidates.append(Path(override) / name)
    candidates.append((Path(data_dir) if data_dir is not None else DATA) / "models" / name)
    candidates.append((Path(t3_dir) if t3_dir is not None else T3_MODELS) / name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    searched = ", ".join(str(path) for path in candidates)
    raise FileNotFoundError(f"Missing speech model {name} (searched: {searched})")


def cpu_threads():
    env_threads = os.getenv("OMP_NUM_THREADS")
    if env_threads and env_threads.isdigit() and int(env_threads) > 0:
        return int(env_threads)
    allowed = sorted(os.sched_getaffinity(0))
    topology = Path("/sys/devices/system/cpu")
    seen_cores = set()
    distinct = []
    for cpu in allowed:
        try:
            siblings = (topology / f"cpu{cpu}/topology/thread_siblings_list").read_text().strip()
        except OSError:
            siblings = str(cpu)
        if siblings not in seen_cores:
            seen_cores.add(siblings)
            distinct.append(cpu)
    return max(1, len(distinct) or len(allowed))


def load_asr_model(model_cls, path, requested="auto"):
    backend = (requested or "auto").strip().lower()
    if backend == "cpu":
        os.environ["TRANSCRIBE_BACKENDS"] = "cpu"
        return model_cls(path, backend="cpu")
    try:
        return model_cls(path, backend=backend)
    except Exception as error:
        if backend != "auto":
            raise
        print(f"GPU speech backend unavailable ({error}); falling back to CPU", file=sys.stderr, flush=True)
        os.environ["TRANSCRIBE_BACKENDS"] = "cpu"
        return model_cls(path, backend="cpu")


def warmup_stream(session):
    """Compile Vulkan compute pipelines once so the first hold has warm latency."""
    stream = session.stream()
    try:
        stream.feed(array("f", [0.0] * 35200))
        stream.finalize()
    finally:
        stream.reset()


def recognize():
    native = DATA / "engine-0.5.1"
    os.environ["TRANSCRIBE_LIBRARY"] = str(native / "transcribe_cpp_native/_native/libtranscribe.so")
    sys.path.insert(0, str(native))
    emit("progress", "Loading speech models…")
    from transcribe_cpp import Model

    parakeet_path = resolve_model("parakeet-unified-en-0.6b-Q8_0.gguf")
    silero_path = resolve_model("silero-vad-v6.2-F32.gguf")
    requested_backend = os.getenv("DESKTOP_DICTATION_BACKEND", "auto")
    with load_asr_model(Model, parakeet_path, requested_backend) as model, \
         Model(silero_path, backend="cpu") as silero:
        n_threads = cpu_threads() if model.backend.upper() == "CPU" else 0
        with model.session(n_threads=n_threads) as session, silero.vad_session(n_threads=1) as vad:
            if model.backend.upper() != "CPU":
                warmup_stream(session)
            stream = None
            for raw_line in sys.stdin.buffer:
                line = raw_line.rstrip(b"\r\n")
                if line == b":start" and stream is None:
                    settings = merge_settings(read_settings(T3_CLIENT_SETTINGS), read_settings(CONFIG))
                    terms = [w["term"] for w in settings.get("speechCustomWords", [])]
                    stream = session.stream(vocabulary=terms if terms and model.supports("vocabulary") else None)
                    gate = SpeechGate(vad, silero.vad_info.frame_samples) if settings.get("speechSilenceFiltering", True) else None
                    emit("progress", "Listening…")
                elif stream is None or line == b":start":
                    raise ValueError("Unexpected recording command")
                elif line == b":finish":
                    if gate:
                        tail = gate.filter(array("f"), final=True)
                        if tail:
                            stream.feed(tail)
                    stream.finalize()
                    emit("final", clean(stream.text().full, settings))
                    stream.reset()
                    stream = None
                else:
                    samples = array("h", base64.b64decode(line, validate=True))
                    pcm = array("f", (sample / 32768.0 for sample in samples))
                    if gate:
                        pcm = gate.filter(pcm)
                    if pcm and stream.feed(pcm).result_changed:
                        emit("partial", clean(stream.text().display, settings))
            if stream is not None:
                raise EOFError("Recording ended before :finish")


if __name__ == "__main__":
    try:
        recognize()
    except Exception as error:
        print("Dictation engine:", error, file=sys.stderr)
        sys.exit(1)
