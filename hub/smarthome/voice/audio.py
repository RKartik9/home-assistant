"""Microphone capture: always yields 16 kHz mono int16 chunks of 1280 samples (80 ms)."""
from __future__ import annotations

import logging
import queue
from typing import Optional

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

RATE = 16000
CHUNK = 1280  # what openWakeWord expects


class MicStream:
    def __init__(self, device: Optional[str | int] = None):
        self.device = device
        self.q: queue.Queue[np.ndarray] = queue.Queue(maxsize=200)
        self._buf = np.zeros(0, dtype=np.int16)
        self._stream: Optional[sd.InputStream] = None
        self._in_rate = RATE

    def start(self) -> None:
        try:
            self._open(RATE)
        except sd.PortAudioError:
            info = sd.query_devices(self.device, "input")
            rate = int(info["default_samplerate"])
            log.info("mic does not support 16 kHz; capturing at %d Hz and resampling", rate)
            self._open(rate)

    def _open(self, rate: int) -> None:
        self._in_rate = rate
        self._stream = sd.InputStream(samplerate=rate, channels=1, dtype="int16", device=self.device,
                                      blocksize=int(CHUNK * rate / RATE), callback=self._callback)
        self._stream.start()

    def _callback(self, indata, frames, time_info, status) -> None:
        data = indata[:, 0].copy()
        if self._in_rate != RATE:
            n_out = int(len(data) * RATE / self._in_rate)
            x_old = np.linspace(0, 1, len(data), endpoint=False)
            x_new = np.linspace(0, 1, n_out, endpoint=False)
            data = np.interp(x_new, x_old, data.astype(np.float32)).astype(np.int16)
        self._buf = np.concatenate([self._buf, data])
        while len(self._buf) >= CHUNK:
            chunk, self._buf = self._buf[:CHUNK], self._buf[CHUNK:]
            try:
                self.q.put_nowait(chunk)
            except queue.Full:  # processing fell behind: drop oldest audio
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass
                self.q.put_nowait(chunk)

    def read(self, timeout: float = 1.0) -> Optional[np.ndarray]:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def clear(self) -> None:
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
