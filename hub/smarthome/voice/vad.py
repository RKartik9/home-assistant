"""Record one spoken command after the wake word, stopping on silence."""
from __future__ import annotations

from collections import deque
from typing import Callable, Optional

import numpy as np
import webrtcvad

from smarthome.voice.audio import RATE, MicStream

FRAME = 320          # 20 ms at 16 kHz
FRAME_MS = 20
START_WINDOW = 15    # look at the last 300 ms ...
START_VOICED = 9     # ... and call it speech once >= 180 ms of it is voiced (ignores clicks/breaths)
PRE_ROLL_CHUNKS = 6  # keep ~480 ms before speech starts so the first syllable isn't cut


class CommandRecorder:
    def __init__(self, aggressiveness: int = 2):
        self.vad = webrtcvad.Vad(aggressiveness)

    def record(self, mic: MicStream, max_seconds: float = 8.0, end_silence_ms: int = 1000,
               start_timeout_s: float = 5.0,
               on_chunk: Optional[Callable[[np.ndarray], None]] = None) -> Optional[np.ndarray]:
        """Return float32 audio in [-1, 1], or None if nobody spoke.

        Waits up to start_timeout_s for *sustained* speech (a short blip after the beep doesn't count),
        then records until end_silence_ms of silence or max_seconds of speech.
        """
        pre: deque[np.ndarray] = deque(maxlen=PRE_ROLL_CHUNKS)
        chunks: list[np.ndarray] = []
        window: deque[bool] = deque(maxlen=START_WINDOW)
        started = False
        silence_ms = 0
        waited_ms = 0
        spoken_ms = 0
        while True:
            chunk = mic.read(timeout=2.0)
            if chunk is None:
                break
            if on_chunk is not None:
                on_chunk(chunk)
            chunk_ms = len(chunk) * 1000 // RATE
            if started:
                chunks.append(chunk)
                spoken_ms += chunk_ms
            else:
                pre.append(chunk)
                waited_ms += chunk_ms
            for i in range(0, len(chunk) - FRAME + 1, FRAME):
                voiced = self.vad.is_speech(chunk[i:i + FRAME].tobytes(), RATE)
                if not started:
                    window.append(voiced)
                    if sum(window) >= START_VOICED:
                        started = True
                        chunks = list(pre)
                        silence_ms = 0
                elif voiced:
                    silence_ms = 0
                else:
                    silence_ms += FRAME_MS
            if not started and waited_ms > start_timeout_s * 1000:
                return None
            if started and (silence_ms >= end_silence_ms or spoken_ms >= max_seconds * 1000):
                break
        if not started or not chunks:
            return None
        return np.concatenate(chunks).astype(np.float32) / 32768.0
