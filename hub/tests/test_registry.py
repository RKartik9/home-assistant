import asyncio

import pytest

from smarthome.assistant import handle_text
from smarthome.devices import DeviceUnavailable, Registry, UnknownDevice
from smarthome.mqtt import MqttLink, parse_topic
from smarthome.config import MqttSettings


def test_update_state_emits_only_on_change(registry):
    events = []
    registry.subscribe(lambda d: events.append((d.id, d.on)))
    registry.update_state("esp32-01", 1, True)
    registry.update_state("esp32-01", 1, True)
    registry.update_state("esp32-01", 1, False)
    assert events == [("bedroom_light", True), ("bedroom_light", False)]


def test_unknown_channel_ignored(registry):
    assert registry.update_state("esp32-99", 1, True) is None


def test_command_and_toggle(registry, sender):
    assert asyncio.run(registry.command("hall_fan", "on")) is True
    assert asyncio.run(registry.command("hall_fan", "toggle")) is False
    assert sender.sent == [("hall_fan", "on"), ("hall_fan", "off")]
    assert registry.get("hall_fan").on is False


def test_offline_node_rejects_commands(registry, sender):
    registry.set_node_available("esp32-01", False)
    with pytest.raises(DeviceUnavailable):
        asyncio.run(registry.command("hall_fan", "on"))
    assert sender.sent == []


def test_unknown_device(registry, sender):
    with pytest.raises(UnknownDevice):
        asyncio.run(registry.command("garage", "on"))


def test_parse_topic():
    assert parse_topic("home", "home/esp32-01/relay/3/state") == ("esp32-01", "state", 3)
    assert parse_topic("home", "home/esp32-01/status") == ("esp32-01", "status", None)
    assert parse_topic("home", "home/esp32-01/relay/x/state") is None
    assert parse_topic("home", "other/esp32-01/status") is None


def test_mqtt_messages_update_registry(registry):
    link = MqttLink(MqttSettings(), registry)
    link.handle("home/esp32-01/relay/2/state", b"ON")
    assert registry.get("bedroom_fan").on is True
    link.handle("home/esp32-01/status", b"offline")
    assert registry.get("bedroom_fan").available is False
    link.handle("home/esp32-01/info", b'{"rssi": -60}')
    assert link.node_info["esp32-01"]["rssi"] == -60


def test_handle_text_end_to_end(registry, sender):
    reply = asyncio.run(handle_text("bedroom ka pankha aur light chalu karo", registry, ctx=None))
    assert reply.ok
    assert set(sender.sent) == {("bedroom_fan", "on"), ("bedroom_light", "on")}
    assert reply.lang == "hi" and "Bedroom" in reply.text and ("चालू" in reply.text or "ऑन" in reply.text)


def test_handle_text_query(registry, sender):
    registry.update_state("esp32-01", 7, True)
    reply = asyncio.run(handle_text("is the kitchen light on", registry, ctx=None))
    assert reply.text == "Kitchen Light is on."
    assert sender.sent == []


def test_handle_text_offline(registry, sender):
    registry.set_node_available("esp32-01", False)
    reply = asyncio.run(handle_text("turn on hall light", registry))
    assert not reply.ok
    assert "offline" in reply.text
