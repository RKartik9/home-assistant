"""MQTT link between the hub and ESP32 relay nodes.

Topics (base = settings.mqtt.base_topic, default "home"):
  <base>/<node>/relay/<n>/set    hub  -> node   ON | OFF | TOGGLE
  <base>/<node>/relay/<n>/state  node -> hub    ON | OFF (retained)
  <base>/<node>/status           node -> hub    online | offline (retained, LWT)
  <base>/<node>/info             node -> hub    JSON heartbeat
  <base>/<node>/cmd              hub  -> node   sync
  <base>/hub/status              hub            online | offline (retained, LWT)
"""
from __future__ import annotations

import asyncio
import json
import logging
import socket
from typing import Optional

import aiomqtt

from smarthome.config import MqttSettings
from smarthome.devices import DeviceUnavailable, Registry

log = logging.getLogger(__name__)


def parse_topic(base: str, topic: str) -> Optional[tuple[str, str, Optional[int]]]:
    """Return (node, kind, channel) for state/status/info topics, else None."""
    parts = topic.split("/")
    if len(parts) < 3 or parts[0] != base:
        return None
    node = parts[1]
    if node == "hub":
        return None
    if len(parts) == 5 and parts[2] == "relay" and parts[4] == "state":
        try:
            return node, "state", int(parts[3])
        except ValueError:
            return None
    if len(parts) == 3 and parts[2] in ("status", "info"):
        return node, parts[2], None
    return None


class MqttLink:
    def __init__(self, settings: MqttSettings, registry: Registry):
        self.s = settings
        self.registry = registry
        self.client: Optional[aiomqtt.Client] = None
        self.node_info: dict[str, dict] = {}
        registry.set_sender(self.send)

    @property
    def connected(self) -> bool:
        return self.client is not None

    async def send(self, node: str, channel: int, action: str) -> None:
        if self.client is None:
            raise DeviceUnavailable("hub is not connected to the MQTT broker")
        topic = f"{self.s.base_topic}/{node}/relay/{channel}/set"
        await self.client.publish(topic, action.upper(), qos=1)

    async def request_sync(self, node: str) -> None:
        """Ask a board to republish all its relay states."""
        if self.client is not None:
            await self.client.publish(f"{self.s.base_topic}/{node}/cmd", "sync")

    def handle(self, topic: str, payload: bytes) -> None:
        parsed = parse_topic(self.s.base_topic, topic)
        if parsed is None:
            return
        node, kind, channel = parsed
        text = payload.decode("utf-8", "replace").strip()
        if kind == "state" and channel is not None:
            if text.upper() in ("ON", "OFF"):
                self.registry.update_state(node, channel, text.upper() == "ON")
        elif kind == "status":
            self.registry.set_node_available(node, text.lower() == "online")
        elif kind == "info":
            try:
                info = json.loads(text)
            except json.JSONDecodeError:
                return
            if isinstance(info, dict):
                self.node_info[node] = info
                self.registry.update_node_info(node, info)

    async def run(self) -> None:
        """Connect, subscribe and process messages forever, reconnecting on errors."""
        base = self.s.base_topic
        hub_status = f"{base}/hub/status"
        interval = 2
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self.s.host, port=self.s.port,
                    username=self.s.username, password=self.s.password,
                    identifier=f"smarthome-hub-{socket.gethostname()}",
                    will=aiomqtt.Will(hub_status, "offline", qos=1, retain=True),
                    keepalive=30,
                ) as client:
                    self.client = client
                    interval = 2
                    log.info("connected to MQTT broker %s:%s", self.s.host, self.s.port)
                    await client.publish(hub_status, "online", qos=1, retain=True)
                    await client.subscribe(f"{base}/+/relay/+/state", qos=1)
                    await client.subscribe(f"{base}/+/status", qos=1)
                    await client.subscribe(f"{base}/+/info")
                    # Ask every known node to republish its states.
                    for node in self.registry.nodes:
                        await client.publish(f"{base}/{node}/cmd", "sync")
                    async for message in client.messages:
                        self.handle(str(message.topic), bytes(message.payload or b""))
            except aiomqtt.MqttError as e:
                log.warning("MQTT connection lost (%s); retrying in %ss", e, interval)
            finally:
                if self.client is not None:
                    self.client = None
                    # We can't know relay states while disconnected.
                    for node in self.registry.nodes:
                        self.registry.set_node_available(node, False)
            await asyncio.sleep(interval)
            interval = min(interval * 2, 30)
