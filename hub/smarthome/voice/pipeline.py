"""wake word -> record -> speech-to-text -> intent -> relays -> spoken reply.

Runs in its own thread (audio + ML are blocking); device commands are handed
to the hub's asyncio loop.
"""
from __future__ import annotations

import asyncio
import logging
import math
import threading
import time
from typing import Callable

import numpy as np

from smarthome.assistant import handle_text
from smarthome.config import VoiceSettings, resolve_path
from smarthome.devices import Registry

log = logging.getLogger(__name__)


class VoiceAssistant:
    def __init__(self, settings: VoiceSettings, registry: Registry, loop: asyncio.AbstractEventLoop):
        # Import here so a missing package raises ImportError at construction time.
        import faster_whisper  # noqa: F401
        import openwakeword  # noqa: F401
        import sounddevice  # noqa: F401
        import webrtcvad  # noqa: F401

        self.s = settings
        self.registry = registry
        self.loop = loop
        self.status = "starting"
        self._stop = threading.Event()
        self._listen_now = threading.Event()   # "tap to talk" from the web app
        self._listeners: list[Callable[[dict], None]] = []
        self._thread = threading.Thread(target=self._run, name="voice", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ---- live events for the web app (called from the voice thread) -------
    def add_listener(self, fn: Callable[[dict], None]) -> None:
        self._listeners.append(fn)

    def _emit(self, **event) -> None:
        for fn in self._listeners:
            try:
                fn(event)
            except Exception:
                log.debug("voice listener failed", exc_info=True)

    def _state(self, state: str, **extra) -> None:
        self.status = state
        self._emit(event="state", state=state, **extra)

    def listen_now(self) -> bool:
        """Start listening for a command without the wake word (mic button in the web app)."""
        if self.status != "listening":
            return False
        self._listen_now.set()
        return True

    def _level(self, chunk: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) + 1.0
        db = 20 * math.log10(rms)          # ~45 dB room noise ... ~80 dB loud speech
        self._emit(event="level", level=round(min(1.0, max(0.0, (db - 45) / 35)), 3))

    def _hint_phrases(self) -> list[str]:
        phrases = []
        for d in self.registry.all():
            phrases.append(d.name)
            phrases.extend(a for a in d.aliases if a.isascii())
        return phrases

    def _run(self) -> None:
        from smarthome.voice.audio import MicStream
        from smarthome.voice.stt import Transcriber
        from smarthome.voice.tts import Speaker, beep
        from smarthome.voice.vad import CommandRecorder
        from smarthome.voice.wakeword import WakeWord

        try:
            self.status = "loading models"
            wake = WakeWord(self.s.wake_word, self.s.wake_threshold)
            stt = Transcriber(self.s.stt_model, self.s.stt_device, self.s.stt_compute_type,
                              self.s.language, self._hint_phrases())
            speaker = Speaker(self.s.tts.enabled, resolve_path(self.s.tts.voice_model),
                              resolve_path(self.s.tts.voice_model_hi) if self.s.tts.voice_model_hi else None)
            recorder = CommandRecorder()
            mic = MicStream(self.s.input_device)
            mic.start()
            acks = {"en": self.s.wake_reply_en, "hi": self.s.wake_reply_hi}
            if self.s.wake_reply:
                for lng, phrase in acks.items():
                    speaker.prepare(phrase, lng)  # cached: plays instantly after the wake word
        except Exception as e:
            self.status = f"error: {e}"
            log.exception("voice pipeline failed to start")
            return

        self._state("listening")
        log.info("voice ready — say '%s' and then your command", self.s.wake_word.replace("_", " "))
        try:
            near_peak, near_until = 0.0, 0.0
            lang = self.s.default_reply_language  # follows the language of the last command
            sorry = {"en": ("I didn't hear a command.", "Sorry, I didn't catch that."),
                     "hi": ("कुछ सुनाई नहीं दिया।", "समझ नहीं आया, फिर से बोलिए।")}
            while not self._stop.is_set():
                chunk = mic.read()
                if chunk is None and not self._listen_now.is_set():
                    continue
                score = 1.0 if self._listen_now.is_set() else wake.score(chunk)
                self._listen_now.clear()
                if score < wake.threshold:
                    # Log near-misses (once per attempt) so the threshold can be tuned from the logs.
                    now = time.monotonic()
                    if score >= 0.1:
                        near_peak, near_until = max(near_peak, score), now + 1.0
                    elif near_peak and now > near_until:
                        log.info("wake word almost heard (score %.2f, needs %.2f)", near_peak, wake.threshold)
                        near_peak = 0.0
                    continue
                near_peak = 0.0

                self._state("wake")
                log.info("wake word detected")
                if self.s.wake_reply:
                    speaker.say(acks[lang], lang)
                    mic.clear()  # drop our own voice picked up by the mic
                elif self.s.beep:
                    beep()
                    mic.clear()  # drop the beep picked up by the mic
                self._state("recording")
                audio = recorder.record(mic, self.s.max_command_seconds, self.s.end_silence_ms,
                                        on_chunk=self._level)

                if audio is None:
                    log.info("no command heard after the wake word")
                    self._state("speaking", reply=sorry[lang][0], ok=False)
                    speaker.say(sorry[lang][0], lang)
                else:
                    self._state("thinking")
                    t0 = time.monotonic()
                    text, stt_lang = stt.transcribe(audio)
                    log.info("heard (%s, %.1fs of audio, transcribed in %.1fs): %r", stt_lang,
                             len(audio) / 16000, time.monotonic() - t0, text)
                    self._emit(event="heard", heard=text)
                    if not text:
                        self._state("speaking", reply=sorry[lang][1], ok=False)
                        speaker.say(sorry[lang][1], lang)
                    else:
                        fut = asyncio.run_coroutine_threadsafe(handle_text(text, self.registry, "voice", stt_lang), self.loop)
                        try:
                            # The relays are already switched at this point; speaking the reply comes after.
                            reply = fut.result(timeout=10)
                            log.info("done %.1fs after you stopped talking — reply: %s",
                                     time.monotonic() - t0 + self.s.end_silence_ms / 1000, reply.text)
                            lang = reply.lang
                            self._state("speaking", heard=text, reply=reply.text, ok=reply.ok,
                                        actions=reply.actions)
                            speaker.say(reply.text, lang)
                        except Exception:
                            log.exception("command failed")
                            self._state("speaking", heard=text, reply="Sorry, something went wrong.", ok=False)
                            speaker.say("Sorry, something went wrong.")

                mic.clear()
                wake.reset()
                self._state("listening")
        finally:
            mic.stop()
            self.status = "stopped"
