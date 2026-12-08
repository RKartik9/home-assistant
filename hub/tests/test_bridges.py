import asyncio

import pytest
from fastapi.testclient import TestClient

from smarthome.api import create_app
from smarthome.bridges.alexa_hue import HueEmulator
from smarthome.bridges.google_home import GoogleHomeBridge
from smarthome.config import GoogleHomeSettings


@pytest.fixture
def google(registry, sender, tmp_path):
    s = GoogleHomeSettings(enabled=True, project_id="my-proj", client_id="cid",
                           client_secret="secret", link_pin="1234")
    return GoogleHomeBridge(registry, s, token_path=tmp_path / "tokens.json")


def test_google_sync(google):
    out = google.sync("r1")
    devs = {d["id"]: d for d in out["payload"]["devices"]}
    assert devs["bedroom_fan"]["type"] == "action.devices.types.FAN"
    assert devs["hall_light"]["traits"] == ["action.devices.traits.OnOff"]
    assert devs["hall_light"]["roomHint"] == "Hall"
    assert "tube light" in devs["hall_light"]["name"]["nicknames"]


def test_google_execute_and_query(google, sender):
    body = {"requestId": "r2", "inputs": [{"intent": "action.devices.EXECUTE", "payload": {"commands": [{
        "devices": [{"id": "hall_fan"}, {"id": "nope"}],
        "execution": [{"command": "action.devices.commands.OnOff", "params": {"on": True}}]}]}}]}
    out = asyncio.run(google.fulfill(body))
    results = out["payload"]["commands"]
    assert results[0] == {"ids": ["hall_fan"], "status": "SUCCESS", "states": {"on": True, "online": True}}
    assert results[1]["errorCode"] == "deviceNotFound"
    assert sender.sent == [("hall_fan", "on")]

    q = asyncio.run(google.fulfill({"requestId": "r3", "inputs": [
        {"intent": "action.devices.QUERY", "payload": {"devices": [{"id": "hall_fan"}]}}]}))
    assert q["payload"]["devices"]["hall_fan"] == {"online": True, "status": "SUCCESS", "on": True}


def test_google_oauth_flow_and_auth(registry, google):
    client = TestClient(create_app(registry, [google]))
    redirect = "https://oauth-redirect.googleusercontent.com/r/my-proj"

    # Fulfillment without a token is rejected
    assert client.post("/api/google/fulfillment", json={}).status_code == 401
    # Bad redirect / wrong PIN
    assert client.get("/api/google/oauth/authorize",
                      params={"client_id": "cid", "redirect_uri": "https://evil.example/r/my-proj"}).status_code == 400
    form = {"client_id": "cid", "redirect_uri": redirect, "state": "xyz", "pin": "0000"}
    assert client.post("/api/google/oauth/authorize", data=form).status_code == 403

    form["pin"] = "1234"
    r = client.post("/api/google/oauth/authorize", data=form, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(redirect + "?code=")
    code = r.headers["location"].split("code=")[1].split("&")[0]

    tok = client.post("/api/google/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "client_id": "cid", "client_secret": "secret"}).json()
    assert "access_token" in tok and "refresh_token" in tok
    # Codes are single-use
    assert client.post("/api/google/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "client_id": "cid",
        "client_secret": "secret"}).status_code == 400

    headers = {"Authorization": f"Bearer {tok['access_token']}"}
    r = client.post("/api/google/fulfillment", headers=headers,
                    json={"requestId": "x", "inputs": [{"intent": "action.devices.SYNC"}]})
    assert r.status_code == 200 and len(r.json()["payload"]["devices"]) == 8

    refreshed = client.post("/api/google/oauth/token", data={
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
        "client_id": "cid", "client_secret": "secret"}).json()
    assert "access_token" in refreshed


def test_hue_emulator(registry, sender):
    hue = HueEmulator(registry, "192.168.1.10", 80)
    client = TestClient(hue.app())
    assert "Philips hue bridge" in client.get("/description.xml").text
    assert client.post("/api", json={"devicetype": "Echo"}).json()[0]["success"]["username"]

    lights = client.get("/api/smarthome/lights").json()
    assert len(lights) == 8
    lid = next(k for k, v in lights.items() if v["name"] == "Bedroom Fan")

    r = client.put(f"/api/smarthome/lights/{lid}/state", json={"on": True})
    assert r.json() == [{"success": {f"/lights/{lid}/state/on": True}}]
    assert sender.sent == [("bedroom_fan", "on")]
    assert client.get(f"/api/smarthome/lights/{lid}").json()["state"]["on"] is True

    resp = hue.ssdp_response("urn:schemas-upnp-org:device:basic:1").decode()
    assert "LOCATION: http://192.168.1.10:80/description.xml" in resp


def test_api_devices_and_command(registry, sender):
    client = TestClient(create_app(registry))
    assert len(client.get("/api/devices").json()) == 8
    assert client.post("/api/devices/tv_socket", json={"action": "on"}).json()["expected"] == "on"
    assert client.post("/api/devices/nope", json={"action": "on"}).status_code == 404
    r = client.post("/api/command", json={"text": "sab pankhe band karo"}).json()
    assert r["ok"] and len(r["actions"]) == 3
    with client.websocket_connect("/api/ws") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and len(snap["devices"]) == 8
    assert client.get("/").status_code == 200
