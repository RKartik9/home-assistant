"""Offline speech-to-text with faster-whisper (multilingual: English, Hindi, Hinglish)."""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np

from smarthome.config import PROJECT_ROOT

log = logging.getLogger(__name__)


class Transcriber:
    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8",
                 language: Optional[str] = None, hint_phrases: list[str] = ()):
        from faster_whisper import WhisperModel

        log.info("loading whisper '%s' on %s (first run downloads the model)...", model, device)
        self.model = WhisperModel(model, device=device, compute_type=compute_type,
                                  download_root=str(PROJECT_ROOT / "models" / "whisper"))
        self.language = language
        # Priming text: biases spelling of device names and keeps Hinglish in Latin script.
        examples = "Turn on the bedroom light. Hall ka pankha band karo. Kitchen ki light chalu karo."
        self.prompt = (examples + " " + ", ".join(hint_phrases))[:800]

    def _run(self, audio: np.ndarray, language: Optional[str]) -> tuple[str, str]:
        segments, info = self.model.transcribe(
            audio, language=language, initial_prompt=self.prompt, beam_size=5,
            condition_on_previous_text=False, vad_filter=False, without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip(), info.language

    def transcribe(self, audio: np.ndarray) -> tuple[str, str]:
        """Return (text, detected_language)."""
        text, lang = self._run(audio, self.language)
        # Auto-detect sometimes picks Urdu/Punjabi/etc. for Hindi speech (and writes it in a script
        # the intent parser can't read). Only English and Hindi are expected: redo it as Hindi.
        if self.language is None and lang not in ("en", "hi"):
            log.info("detected %r, re-transcribing as Hindi", lang)
            text, _ = self._run(audio, "hi")
            lang = "hi"
        return text, lang
