"""Voice events reach the web app over the WebSocket; the mic button endpoint works."""
import asyncio
import json

from fastapi.testclient import TestClient

from smarthome.api import create_app


class FakeVoice:
    class S:
        wake_word = "hey buddy"

    def __init__(self):
        self.s = self.S()
        self.status = "listening"
        self.loop = None
        self.listeners = []
        self.triggered = False

    def add_listener(self, fn):
        self.listeners.append(fn)

    def emit(self, **ev):
        for fn in self.listeners:
            fn(ev)

    def listen_now(self):
        self.triggered = self.status == "listening"
        return self.triggered


def test_voice_events_and_listen(registry):
    voice = FakeVoice()
    app = create_app(registry, voice=voice)
    with TestClient(app) as client:
        voice.loop = client.portal.call(asyncio.get_running_loop)
        assert client.get("/api/voice").json() == {"enabled": True, "status": "listening", "wake_word": "hey buddy"}
        with client.websocket_connect("/api/ws") as ws:
            assert json.loads(ws.receive_text())["type"] == "snapshot"
            voice.emit(event="state", state="speaking", heard="hall ka fan", reply="जी, Hall Fan चालू कर दिया।")
            msg = json.loads(ws.receive_text())
            assert msg == {"type": "voice", "event": "state", "state": "speaking", "heard": "hall ka fan",
                           "reply": "जी, Hall Fan चालू कर दिया।"}
            voice.emit(event="level", level=0.5)
            assert json.loads(ws.receive_text())["level"] == 0.5
        assert client.post("/api/voice/listen").status_code == 200 and voice.triggered
        voice.status = "thinking"
        assert client.post("/api/voice/listen").status_code == 409
