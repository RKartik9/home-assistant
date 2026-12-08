"""Records every state change into the Store so run time and energy can be computed.

Event kinds written to the `events` table:
  state    value 1/0   relay confirmed on/off (source = ui, voice, alexa, google, switch, sync, ...)
  offline  -           board dropped off: state unknown from here
  gap      -           hub was not running: state unknown from here
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from smarthome.devices import Device, Registry
from smarthome.store import Store

log = logging.getLogger(__name__)
HEARTBEAT_S = 30


class HistoryRecorder:
    def __init__(self, registry: Registry, store: Store):
        self.registry = registry
        self.store = store
        # last thing recorded per device: (on, available)
        self._last: dict[str, tuple[Optional[bool], bool]] = {}
        self._task: Optional[asyncio.Task] = None

    def start(self) -> None:
        self._close_open_intervals(at=self.store.kv_get("hub_alive"))
        self.registry.subscribe(self.on_change)
        self._task = asyncio.create_task(self._heartbeat(), name="history-heartbeat")

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
        self._close_open_intervals(at=time.time())

    def _close_open_intervals(self, at: Optional[float]) -> None:
        """Devices whose last event says 'on' get a gap marker, so downtime isn't counted as run time."""
        last = self.store.last_events()
        for dev_id, ev in last.items():
            if ev["kind"] == "state" and ev["value"] == 1:
                ts = max(at or ev["ts"], ev["ts"])
                self.store.add_event(dev_id, "gap", ts=ts)
        self._last.clear()

    async def _heartbeat(self) -> None:
        while True:
            self.store.kv_set("hub_alive", time.time())
            await asyncio.sleep(HEARTBEAT_S)

    def on_change(self, d: Device) -> None:
        prev = self._last.get(d.id)
        if not d.available:
            if prev is None or prev[1]:
                self.store.add_event(d.id, "offline", source=d.last_source)
            self._last[d.id] = (d.on, False)
            return
        if d.on is None:
            return
        if prev is None or not prev[1] or prev[0] != d.on:
            self.store.add_event(d.id, "state", 1 if d.on else 0, source=d.last_source)
            self._last[d.id] = (d.on, True)
