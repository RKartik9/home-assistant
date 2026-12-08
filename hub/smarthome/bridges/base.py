"""Interface every ecosystem bridge (Alexa, Google, Matter, ...) implements.

A bridge only translates between its ecosystem and the Registry; it never
talks to MQTT or the ESP32 directly. Adding an ecosystem = adding a Bridge.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter

from smarthome.devices import Device, Registry


class Bridge:
    name = "bridge"

    def __init__(self, registry: Registry):
        self.registry = registry

    def router(self) -> Optional[APIRouter]:
        """Routes to mount on the main API (port 8123), if any."""
        return None

    async def start(self) -> None:
        """Start background work (servers, discovery). Called once at startup."""

    async def stop(self) -> None:
        """Clean up. Called once at shutdown."""

    def on_state_change(self, device: Device) -> None:
        """Called whenever a device changes state or availability."""
