import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from smarthome.api import create_app
from smarthome.config import DEFAULT_CONFIG_DIR, load_devices
from smarthome.devices import ConfigError, Registry
from smarthome.history import HistoryRecorder
from smarthome.stats import Stats, bucket_edges, build_intervals, split_into_buckets
from smarthome.store import Store

from conftest import FakeSender


@pytest.fixture
def home(tmp_path):
    store = Store(tmp_path / "t.db")
    assert store.seed_from_yaml(load_devices(DEFAULT_CONFIG_DIR))
    assert not store.seed_from_yaml(load_devices(DEFAULT_CONFIG_DIR))  # only once
    reg = Registry(store)
    sender = FakeSender(reg)
    reg.set_sender(sender)
    reg.set_node_available("esp32-01", True)
    for d in reg.all():
        reg.update_state(d.node, d.channel, False)
    return store, reg, sender


def ev(ts, dev, kind, value=None, i=[0]):
    i[0] += 1
    return {"id": i[0], "ts": ts, "device_id": dev, "kind": kind, "value": value, "source": None}


def test_build_intervals_and_counts():
    events = [ev(50, "a", "state", 1), ev(100, "a", "state", 0), ev(200, "a", "state", 1),
              ev(300, "a", "gap"), ev(400, "a", "state", 1), ev(450, "a", "offline")]
    out = build_intervals(events, start=0, end=1000, now=2000)["a"]
    assert out["intervals"] == [(50, 100), (200, 300), (400, 450)]
    assert out["on_count"] == 1          # only the off->on at t=200 is a real switch-on
    # Clipped to the window; on before start counts from start, still on at end runs to `now`
    out = build_intervals([ev(10, "b", "state", 1)], start=100, end=1000, now=500)["b"]
    assert out["intervals"] == [(100, 500)]


def test_split_into_buckets():
    assert split_into_buckets([(5, 25)], [0, 10, 20, 30]) == [5, 10, 5]
    edges = bucket_edges(time.time() - 3 * 86400, time.time(), "day")
    assert 4 <= len(edges) <= 5 and all(b - a > 82000 for a, b in zip(edges, edges[1:]))


def test_registry_loads_from_store_with_watts(home):
    store, reg, _ = home
    assert len(reg.devices) == 8
    assert reg.get("bedroom_fan").watts == 75 and reg.get("hall_light").watts == 9
    assert reg.rooms["bedroom"].name == "Bedroom"


def test_add_edit_remove_device_persists(home, tmp_path):
    store, reg, _ = home
    reg.update_node_info("esp32-02", {"channels": 4})
    reg.set_node_available("esp32-02", True)
    reg.update_state("esp32-02", 3, True)        # relay already on before it is named
    reg.add_room("Balcony", ["chhat"])
    dev = reg.add_device(name="Balcony Bulb", type="light", node="esp32-02", channel=3, room="balcony",
                         watts=12, aliases=["balcony batti"])
    assert dev.id == "balcony_bulb" and dev.on is True and dev.available
    with pytest.raises(ConfigError, match="already used"):
        reg.add_device(name="Other", type="fan", node="esp32-02", channel=3)
    with pytest.raises(ConfigError, match="channel must be"):
        reg.add_device(name="Other", type="fan", node="esp32-02", channel=5)

    reg.update_device("balcony_bulb", name="Balcony Light", watts=15, channel=4)
    reg2 = Registry(store)                        # a restart sees the same config
    d2 = reg2.get("balcony_bulb")
    assert (d2.name, d2.watts, d2.channel, d2.room) == ("Balcony Light", 15, 4, "balcony")
    assert reg2.nodes >= {"esp32-01", "esp32-02"}

    reg.remove_room("balcony")
    assert reg.get("balcony_bulb").room is None
    reg.remove_device("balcony_bulb")
    assert "balcony_bulb" not in Registry(store).devices


def test_new_device_is_understood_by_voice(home):
    from smarthome.intent import parse
    _, reg, _ = home
    reg.set_node_available("esp32-02", True)
    reg.add_room("Balcony")
    reg.add_device(name="Balcony Bulb", type="light", node="esp32-02", channel=1, room="balcony")
    r = parse("balcony ki light jala do", reg)
    assert r.ok and r.commands[0].device_ids == ["balcony_bulb"]


def test_source_attribution(home):
    _, reg, _ = home
    asyncio.run(reg.command("hall_fan", "on", "voice"))
    assert reg.get("hall_fan").last_source == "voice"
    reg.update_state("esp32-01", 5, False)        # nobody asked: wall switch
    assert reg.get("hall_fan").last_source == "switch"


def test_history_and_stats(home):
    store, reg, _ = home
    rec = HistoryRecorder(reg, store)
    reg.subscribe(rec.on_change)
    now = time.time()
    # Bedroom fan (75 W) ran 2 hours, switched on twice
    store.add_event("bedroom_fan", "state", 0, ts=now - 4 * 3600)
    store.add_event("bedroom_fan", "state", 1, "ui", ts=now - 3 * 3600)
    store.add_event("bedroom_fan", "state", 0, "ui", ts=now - 2 * 3600)
    store.add_event("bedroom_fan", "state", 1, "voice", ts=now - 1 * 3600)
    store.add_event("bedroom_fan", "state", 0, "voice", ts=now)
    store.app_settings()
    store.save_app_settings({"tariff_per_kwh": 10})
    s = Stats(reg, store).summary(now - 5 * 3600, now + 1)
    fan = next(x for x in s["devices"] if x["id"] == "bedroom_fan")
    assert fan["runtime_h"] == pytest.approx(2, abs=1e-3)
    assert fan["kwh"] == pytest.approx(0.15, abs=1e-4)
    assert fan["cost"] == pytest.approx(1.5, abs=1e-3)
    assert fan["on_count"] == 2
    assert s["totals"]["kwh"] == pytest.approx(0.15, abs=1e-4)

    # Live changes are recorded with their source
    asyncio.run(reg.command("kitchen_light", "on", "alexa"))
    last = store.recent_events(limit=1)[0]
    assert (last["device_id"], last["kind"], last["value"], last["source"]) == ("kitchen_light", "state", 1, "alexa")

    ts = Stats(reg, store).timeseries(now - 5 * 3600, now + 1, "hour")
    assert sum(ts["series"]["bedroom_fan"]["runtime_h"]) == pytest.approx(2, abs=1e-3)


def test_gap_closes_open_interval_after_crash(home):
    store, reg, _ = home
    now = time.time()
    store.add_event("hall_light", "state", 1, ts=now - 3600)
    store.kv_set("hub_alive", now - 1800)          # hub died 30 min ago with the light on
    HistoryRecorder(reg, store)._close_open_intervals(at=store.kv_get("hub_alive"))
    s = Stats(reg, store).summary(now - 7200, now)
    light = next(x for x in s["devices"] if x["id"] == "hall_light")
    assert light["runtime_h"] == pytest.approx(0.5, abs=1e-3)


def test_setup_and_report_api(home):
    store, reg, sender = home
    client = TestClient(create_app(reg, store=store, stats=Stats(reg, store)))
    reg.set_node_available("esp32-02", True)

    r = client.post("/api/config/rooms", json={"name": "Study"})
    assert r.status_code == 201 and r.json()["id"] == "study"
    r = client.post("/api/config/devices", json={"name": "Desk Lamp", "type": "light", "node": "esp32-02",
                                                 "channel": 1, "room": "study", "watts": 7})
    assert r.status_code == 201, r.text
    assert client.post("/api/config/devices", json={"name": "X", "type": "fan", "node": "esp32-02",
                                                    "channel": 1}).status_code == 400
    assert client.put("/api/config/devices/desk_lamp", json={"watts": 8}).json()["watts"] == 8
    assert client.post("/api/nodes/esp32-02/channels/2", json={"action": "on"}).status_code == 200
    assert sender.sent[-1] == ("esp32-02/2", "on")
    nodes = {n["id"]: n for n in client.get("/api/nodes").json()}
    assert nodes["esp32-02"]["channel_list"][0]["device_id"] == "desk_lamp"
    assert client.delete("/api/config/devices/desk_lamp").status_code == 204

    assert client.put("/api/app-settings", json={"tariff_per_kwh": 7.5}).json()["tariff_per_kwh"] == 7.5
    assert client.get("/api/stats/summary").json()["tariff_per_kwh"] == 7.5
    assert "buckets" in client.get("/api/stats/timeseries", params={"bucket": "hour"}).json()
    assert "devices" in client.get("/api/stats/timeline").json()

    pdf = client.get("/api/reports/summary.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and len(pdf.content) > 2000
    csv = client.get("/api/reports/summary.csv").text
    assert csv.splitlines()[0].startswith("device_id,device,room")
    assert client.get("/api/reports/events.csv").status_code == 200
    assert client.get("/api/stats/summary", params={"start": 10, "end": 5}).status_code == 400
