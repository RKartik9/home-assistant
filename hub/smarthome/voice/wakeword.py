"""Wake word detection, offline on CPU.

Two engines, picked from voice.wake_word in settings.yaml:

* openWakeWord built-in models ("hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy") or a custom
  .onnx/.tflite model file -> neural detector, score 0..1 compared with wake_threshold.
* Any other phrase ("hey buddy", "ok house", ...) -> a Vosk recogniser restricted to that phrase
  (plus a catch-all for other speech). No training needed; change the phrase and restart.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

from smarthome.config import PROJECT_ROOT

log = logging.getLogger(__name__)

# Ordinary words for the recogniser to choose instead of the wake phrase. Without them a tiny grammar
# forces anything vaguely similar ("hey, but he...", "my buddy") into the wake phrase.
DISTRACTORS = """a an the i you he she we they it my your his her our me him us them this that there here
is are was be been am do does did have has had can will would should could may not no yes ok okay
and or but so if then than when what where who why how which all some any one two three
hey hi hello hay high hide hate hit day way say pay may they buddy body bobby buddha bud but bunny
money honey funny daddy body nobody somebody everybody anybody ready study already maybe baby
turn on off light lights fan fans switch room kitchen bedroom hall please thank thanks good
time now go come get got make take see look know want need like just very really well
left right up down out in at to of for from with by about over back home house tv music play stop
""".split()

OWW_BUILTIN = {"hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy"}
VOSK_DIR = PROJECT_ROOT / "models" / "vosk"


def _is_oww(name: str) -> bool:
    return name in OWW_BUILTIN or Path(name).suffix in (".onnx", ".tflite")


class WakeWord:
    def __init__(self, name_or_path: str, threshold: float = 0.5):
        self.threshold = threshold
        self.name = name_or_path
        if _is_oww(name_or_path):
            self._engine = _OpenWakeWord(name_or_path)
        else:
            self._engine = _PhraseSpotter(name_or_path)
            self.threshold = 0.5  # the phrase spotter answers 0 or 1
        log.info("wake word ready: %r (%s, threshold %.2f)", name_or_path,
                 type(self._engine).__name__.strip("_"), self.threshold)

    def score(self, chunk: np.ndarray) -> float:
        return self._engine.score(chunk)

    def detected(self, chunk: np.ndarray) -> bool:
        return self.score(chunk) >= self.threshold

    def reset(self) -> None:
        self._engine.reset()


class _OpenWakeWord:
    def __init__(self, name_or_path: str):
        import openwakeword.utils
        from openwakeword.model import Model

        if Path(name_or_path).suffix not in (".onnx", ".tflite"):
            # Downloads the built-in models (and feature extractors) on first run.
            openwakeword.utils.download_models(model_names=[name_or_path])
        self.model = Model(wakeword_models=[name_or_path], inference_framework="onnx")

    def score(self, chunk: np.ndarray) -> float:
        scores = self.model.predict(chunk)
        return max(scores.values()) if scores else 0.0

    def reset(self) -> None:
        self.model.reset()


def phrase_variants(phrase: str) -> list[str]:
    """'hey buddy' -> ['hey buddy', 'hi buddy', 'hay buddy']: how the greeting often sounds."""
    p = " ".join(phrase.lower().replace("_", " ").split())
    out = [p]
    first, _, rest = p.partition(" ")
    if rest and first in ("hey", "hi", "hay", "hello", "ok", "okay"):
        greet = {"hey": ["hi", "hay"], "hi": ["hey", "hay"], "hay": ["hey", "hi"],
                 "hello": ["hallo"], "ok": ["okay"], "okay": ["ok"]}[first]
        out += [f"{g} {rest}" for g in greet]
    return out


class _PhraseSpotter:
    def __init__(self, phrase: str):
        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel
        except ImportError as e:
            raise RuntimeError("custom wake phrases need vosk: pip install vosk") from e
        models = sorted(p for p in VOSK_DIR.glob("vosk-model*") if p.is_dir()) if VOSK_DIR.exists() else []
        if not models:
            raise RuntimeError(f"no Vosk model in {VOSK_DIR}; run tools/download_models.sh")
        SetLogLevel(-1)
        self.model = Model(str(models[0]))
        self.variants = phrase_variants(phrase)
        # The single words are in the grammar too, so a lone "buddy" or "hey" is recognised as itself
        # instead of being forced into the full phrase; [unk] soaks up all other speech.
        words = {w for v in self.variants for w in v.split()} | set(DISTRACTORS)
        words = sorted(w for w in words if self.model.vosk_model_find_word(w) >= 0)  # only words the model knows
        self.grammar = json.dumps(self.variants + words + ["[unk]"])
        greetings = {"hey", "hi", "hay", "hello", "hallo", "ok", "okay"}
        # Confidence is only checked on the distinctive words: the greeting is short and always scores low.
        self.key_words = {w for v in self.variants for w in v.split()} - greetings or set(self.variants[0].split())
        self.min_conf = 0.9

        def make():
            rec = KaldiRecognizer(self.model, 16000, self.grammar)
            rec.SetWords(True)
            return rec
        self._make = make
        self.rec = self._make()

    def _hit(self, words: list[dict]) -> bool:
        """Only the settled result counts (partial guesses cause false wakes like "hey baby")."""
        seq = [w["word"] for w in words]
        for v in self.variants:
            vs = v.split()
            for i in range(len(seq) - len(vs) + 1):
                if seq[i:i + len(vs)] == vs and all(
                        words[i + k]["conf"] >= self.min_conf for k, w in enumerate(vs) if w in self.key_words):
                    return True
        return False

    def score(self, chunk: np.ndarray) -> float:
        if not self.rec.AcceptWaveform(chunk.astype(np.int16).tobytes()):
            return 0.0
        words = json.loads(self.rec.Result()).get("result", [])
        if words and self._hit(words):
            self.reset()
            return 1.0
        return 0.0

    def reset(self) -> None:
        self.rec = self._make()
