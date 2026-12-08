"""Spoken replies with Piper (offline), falling back to espeak-ng, then silence.

Playback goes through PulseAudio/PipeWire (paplay) when available: it resamples properly and wakes a
sleeping USB speaker without chopping the first word. Audio is padded with a little silence at the start
and normalized so it never clips.
"""
from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

LEAD_IN_S = 0.25      # silence before speech: a suspended speaker takes a moment to wake up
PEAK = 0.75           # normalize to 75% of full scale (Piper output often clips)

# English words commonly found in device/room names, written in Devanagari so the Hindi voice
# pronounces them as Hindi speakers do. (The Hindi voice mangles Latin-script words.)
EN_TO_DEVANAGARI = {
    "bedroom": "बेड रूम", "bed": "बेड", "room": "रूम", "light": "लाइट", "lights": "लाइट्स", "fan": "फैन",
    "fans": "फैन", "hall": "हाल", "kitchen": "किचन", "lamp": "लैंप", "bedside": "बेडसाइड", "night": "नाइट",
    "tv": "टीवी", "socket": "सोकेट", "exhaust": "एग्जॉस्ट", "tube": "ट्यूब", "tubelight": "ट्यूबलाइट",
    "bulb": "बल्ब", "switch": "स्विच", "plug": "प्लग", "living": "लिविंग", "drawing": "ड्रॉइंग",
    "bathroom": "बाथ रूम", "washroom": "वॉश रूम", "toilet": "टॉयलेट", "balcony": "बालकनी", "study": "स्टडी",
    "office": "ऑफिस", "garage": "गैराज", "garden": "गार्डन", "main": "मेन", "ceiling": "सीलिंग",
    "table": "टेबल", "desk": "डेस्क", "mirror": "मिरर", "geyser": "गीज़र", "heater": "हीटर",
    "cooler": "कूलर", "ac": "एसी", "pump": "पंप", "motor": "मोटर", "porch": "पोर्च", "gate": "गेट",
    "door": "डोर", "front": "फ्रंट", "back": "बैक", "kids": "किड्स", "guest": "गेस्ट", "master": "मास्टर",
    "dining": "डाइनिंग", "store": "स्टोर", "pooja": "पूजा", "puja": "पूजा", "mandir": "मंदिर", "led": "एलईडी",
    "strip": "स्ट्रिप", "wall": "वॉल", "corner": "कॉर्नर", "reading": "रीडिंग", "computer": "कंप्यूटर",
    "pc": "पीसी", "charger": "चार्जर", "router": "राउटर", "fridge": "फ्रिज", "washing": "वॉशिंग",
    "machine": "मशीन", "water": "वॉटर", "outside": "आउटसाइड", "inside": "इनसाइड", "left": "लेफ्ट",
    "right": "राइट", "big": "बड़ी", "small": "छोटी", "top": "टॉप", "spot": "स्पॉट", "chandelier": "झूमर",
    "staircase": "सीढ़ी", "stairs": "सीढ़ी", "lobby": "लॉबी", "terrace": "टैरेस", "roof": "छत",
    "pankha": "पंखा", "batti": "बत्ती", "and": "और", "offline": "ऑफ़लाइन",
}
_LATIN_WORD = re.compile(r"[A-Za-z]+")


def hindi_speech(text: str) -> str:
    """'Bedroom Light चालू कर दिया।' -> 'बेडरूम लाइट चालू कर दिया।' (unknown words are left as they are)."""
    return _LATIN_WORD.sub(lambda m: EN_TO_DEVANAGARI.get(m.group(0).lower(), m.group(0)), text)


class Speaker:
    def __init__(self, enabled: bool = True, voice_model: Optional[Path] = None,
                 voice_model_hi: Optional[Path] = None):
        self.enabled = enabled
        self.voices: dict[str, object] = {}
        self._cache: dict[tuple[str, str], tuple[np.ndarray, int]] = {}
        self.espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        self.paplay = shutil.which("paplay")
        if not enabled:
            return
        for lang, path in (("en", voice_model), ("hi", voice_model_hi)):
            if path is None:
                continue
            if not path.exists():
                log.warning("piper voice model not found at %s — run tools/download_models.sh", path)
                continue
            try:
                from piper import PiperVoice
                self.voices[lang] = PiperVoice.load(str(path))
                log.info("piper voice loaded (%s): %s", lang, path.name)
            except Exception as e:
                log.warning("could not load piper voice %s (%s)", path.name, e)

    @property
    def voice(self):
        return self.voices.get("en")

    def _synth(self, text: str, lang: str) -> Optional[tuple[np.ndarray, int]]:
        key = (lang, text)
        if key in self._cache:
            return self._cache[key]
        voice = self.voices.get(lang) or self.voices.get("en")
        if voice is None:
            return None
        spoken = hindi_speech(text) if lang == "hi" and lang in self.voices else text
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            if hasattr(voice, "synthesize_wav"):   # piper-tts >= 1.3
                voice.synthesize_wav(spoken, wf)
            else:                                  # piper-tts 1.2
                voice.synthesize(spoken, wf)
        buf.seek(0)
        with wave.open(buf, "rb") as wf:
            rate = wf.getframerate()
            audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32)
        peak = float(np.abs(audio).max()) if len(audio) else 0.0
        if peak > 0:
            audio *= PEAK * 32767 / peak
        audio = np.concatenate([np.zeros(int(rate * LEAD_IN_S), np.float32), audio,
                                np.zeros(int(rate * 0.05), np.float32)]).astype(np.int16)
        return audio, rate

    def prepare(self, text: str, lang: str = "en") -> None:
        """Synthesize now and keep it, so a fixed phrase (like the wake reply) plays instantly later."""
        if self.enabled:
            out = self._synth(text, lang)
            if out is not None:
                self._cache[(lang, text)] = out

    def _play(self, audio: np.ndarray, rate: int) -> None:
        if self.paplay:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(rate)
                wf.writeframes(audio.tobytes())
            r = subprocess.run([self.paplay], input=buf.getvalue(), capture_output=True, timeout=30)
            if r.returncode == 0:
                return
            log.debug("paplay failed (%s); using sounddevice", r.stderr.decode(errors="ignore").strip())
        sd.play(audio, rate)
        sd.wait()

    def say(self, text: str, lang: str = "en") -> None:
        if not self.enabled or not text:
            return
        try:
            out = self._synth(text, lang)
            if out is not None:
                self._play(*out)
            elif self.espeak:
                subprocess.run([self.espeak, "-v", "hi" if lang == "hi" else "en", text], check=False, timeout=15)
        except Exception:
            log.exception("TTS failed")


def beep(freq: float = 880.0, seconds: float = 0.12) -> None:
    rate = 22050
    t = np.linspace(0, seconds, int(rate * seconds), endpoint=False)
    tone = 0.3 * np.sin(2 * np.pi * freq * t) * np.hanning(len(t))
    try:
        sd.play(tone.astype(np.float32), rate)
        sd.wait()
    except Exception:
        log.debug("beep failed", exc_info=True)
