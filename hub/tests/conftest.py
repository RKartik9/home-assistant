import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smarthome.config import DEFAULT_CONFIG_DIR, load_devices  # noqa: E402
from smarthome.devices import Registry  # noqa: E402


class FakeSender:
    """Stands in for MQTT: records commands and echoes state like an ESP32."""

    def __init__(self, registry: Registry, echo: bool = True):
        self.registry = registry
        self.sent: list[tuple[str, str]] = []
        self.echo = echo

    async def __call__(self, node, channel, action):
        device = self.registry.device_at(node, channel)
        self.sent.append((device.id if device else f"{node}/{channel}", action))
        if self.echo:
            self.registry.update_state(node, channel, action == "on")


@pytest.fixture
def registry() -> Registry:
    reg = Registry.from_config(load_devices(DEFAULT_CONFIG_DIR))
    reg.set_node_available("esp32-01", True)
    for d in reg.all():
        reg.update_state(d.node, d.channel, False)
    return reg


@pytest.fixture
def sender(registry) -> FakeSender:
    s = FakeSender(registry)
    registry.set_sender(s)
    return s
