"""HTTP + WebSocket API and the web app (port 8123).

Control:   /api/devices, /api/command, /api/ws, /api/voice, /api/voice/listen
Setup:     /api/config/devices, /api/config/rooms, /api/nodes, /api/app-settings
Monitor:   /api/stats/summary, /api/stats/timeseries, /api/stats/timeline, /api/events
Reports:   /api/reports/summary.pdf, /api/reports/summary.csv, /api/reports/events.csv
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from smarthome import __version__
from smarthome.assistant import handle_text
from smarthome.bridges.base import Bridge
from smarthome.config import PROJECT_ROOT
from smarthome.devices import ConfigError, Device, DeviceUnavailable, Registry, UnknownDevice

log = logging.getLogger(__name__)
LEGACY_WEB = Path(__file__).parent / "web"
UI_DIST = PROJECT_ROOT / "ui" / "dist"


class ActionBody(BaseModel):
    action: Literal["on", "off", "toggle"]


class CommandBody(BaseModel):
    text: str


class DeviceIn(BaseModel):
    name: str
    type: Literal["light", "fan", "switch"]
    node: str
    channel: int = Field(ge=1, le=64)
    room: Optional[str] = None
    aliases: list[str] = Field(default_factory=list)
    watts: Optional[float] = Field(default=None, ge=0, le=10000)


class DevicePatch(BaseModel):
    name: Optional[str] = None
    type: Optional[Literal["light", "fan", "switch"]] = None
    node: Optional[str] = None
    channel: Optional[int] = Field(default=None, ge=1, le=64)
    room: Optional[str] = None
    aliases: Optional[list[str]] = None
    watts: Optional[float] = Field(default=None, ge=0, le=10000)


class RoomIn(BaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)


class RoomPatch(BaseModel):
    name: Optional[str] = None
    aliases: Optional[list[str]] = None
    sort: Optional[int] = None


class NodePatch(BaseModel):
    name: str


class AppSettingsIn(BaseModel):
    home_name: Optional[str] = Field(default=None, max_length=80)
    tariff_per_kwh: Optional[float] = Field(default=None, ge=0, le=1000)
    currency: Optional[str] = Field(default=None, max_length=5)


def _today_range() -> tuple[float, float]:
    t = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return t.timestamp(), t.timestamp() + 86400


def _range(start: Optional[float], end: Optional[float], max_days: float = 400) -> tuple[float, float]:
    s0, e0 = _today_range()
    start = s0 if start is None else start
    end = e0 if end is None else end
    if end <= start:
        raise HTTPException(400, "end must be after start")
    if end - start > max_days * 86400:
        raise HTTPException(400, f"range too long (max {max_days:g} days)")
    return start, end


def create_app(registry: Registry, bridges: list[Bridge] = (), mqtt=None, voice=None,
               store=None, stats=None) -> FastAPI:
    app = FastAPI(title="SmartHome Hub", version=__version__)
    clients: set[WebSocket] = set()

    def send_all(msg: str) -> None:
        for ws in list(clients):
            asyncio.ensure_future(_safe_send(ws, msg, clients))

    registry.subscribe(lambda d: send_all(json.dumps({"type": "device", "device": d.to_dict()})))
    registry.subscribe_config(lambda: send_all(json.dumps({"type": "snapshot", **registry.snapshot()})))

    if voice is not None and hasattr(voice, "add_listener"):
        # Voice events come from the voice thread: hop onto the event loop before touching websockets.
        voice.add_listener(lambda ev: voice.loop.call_soon_threadsafe(
            send_all, json.dumps({"type": "voice", **ev}, ensure_ascii=False)))

    def need_store():
        if store is None or stats is None:
            raise HTTPException(503, "history store not enabled")

    def config_error(fn):
        try:
            return fn()
        except ConfigError as e:
            raise HTTPException(400, str(e))
        except UnknownDevice:
            raise HTTPException(404, "unknown device")

    # ---- system -----------------------------------------------------------
    @app.get("/api/health")
    async def health():
        return {
            "version": __version__,
            "mqtt_connected": bool(mqtt and mqtt.connected),
            "nodes": getattr(mqtt, "node_info", {}),
            "voice": voice.status if voice else "disabled",
            "bridges": [b.name for b in bridges],
            "time": time.time(),
        }

    @app.get("/api/snapshot")
    async def snapshot():
        return registry.snapshot()

    # ---- control ----------------------------------------------------------
    @app.get("/api/devices")
    async def list_devices():
        return [d.to_dict() for d in registry.all()]

    @app.get("/api/devices/{device_id}")
    async def get_device(device_id: str):
        try:
            return registry.get(device_id).to_dict()
        except UnknownDevice:
            raise HTTPException(404, "unknown device")

    @app.post("/api/devices/{device_id}")
    async def set_device(device_id: str, body: ActionBody):
        try:
            target = await registry.command(device_id, body.action, "ui")
        except UnknownDevice:
            raise HTTPException(404, "unknown device")
        except DeviceUnavailable as e:
            raise HTTPException(503, str(e))
        return {"id": device_id, "expected": "on" if target else "off"}

    @app.post("/api/command")
    async def command(body: CommandBody):
        """Run a typed sentence through the same engine as voice."""
        reply = await handle_text(body.text, registry, "text")
        return reply.to_dict()

    # ---- setup: devices, rooms, boards --------------------------------------
    @app.post("/api/config/devices", status_code=201)
    async def create_device(body: DeviceIn):
        dev = config_error(lambda: registry.add_device(**body.model_dump()))
        if mqtt is not None and mqtt.connected:
            await mqtt.request_sync(dev.node)
        return dev.to_dict()

    @app.put("/api/config/devices/{device_id}")
    async def edit_device(device_id: str, body: DevicePatch):
        return config_error(lambda: registry.update_device(device_id, **body.model_dump(exclude_unset=True))).to_dict()

    @app.delete("/api/config/devices/{device_id}", status_code=204)
    async def delete_device(device_id: str):
        config_error(lambda: registry.remove_device(device_id))
        return Response(status_code=204)

    @app.post("/api/config/rooms", status_code=201)
    async def create_room(body: RoomIn):
        return config_error(lambda: registry.add_room(body.name, body.aliases)).to_dict()

    @app.put("/api/config/rooms/{room_id}")
    async def edit_room(room_id: str, body: RoomPatch):
        return config_error(lambda: registry.update_room(room_id, **body.model_dump(exclude_unset=True))).to_dict()

    @app.delete("/api/config/rooms/{room_id}", status_code=204)
    async def delete_room(room_id: str):
        config_error(lambda: registry.remove_room(room_id))
        return Response(status_code=204)

    @app.get("/api/nodes")
    async def list_nodes():
        return registry.snapshot()["nodes"]

    @app.put("/api/nodes/{node_id}")
    async def rename_node(node_id: str, body: NodePatch):
        config_error(lambda: registry.rename_node(node_id, body.name))
        return {"id": node_id, "name": body.name}

    @app.delete("/api/nodes/{node_id}", status_code=204)
    async def forget_node(node_id: str):
        config_error(lambda: registry.forget_node(node_id))
        return Response(status_code=204)

    @app.post("/api/nodes/{node_id}/channels/{channel}")
    async def drive_channel(node_id: str, channel: int, body: ActionBody):
        """Switch a raw relay channel: find out which bulb/fan a channel controls before naming it."""
        try:
            await registry.command_channel(node_id, channel, body.action)
        except DeviceUnavailable as e:
            raise HTTPException(503, str(e))
        except ConfigError as e:
            raise HTTPException(400, str(e))
        return {"node": node_id, "channel": channel, "action": body.action}

    @app.get("/api/app-settings")
    async def get_app_settings():
        need_store()
        return store.app_settings()

    @app.put("/api/app-settings")
    async def put_app_settings(body: AppSettingsIn):
        need_store()
        return store.save_app_settings(body.model_dump(exclude_none=True))

    # ---- monitoring -------------------------------------------------------
    @app.get("/api/stats/summary")
    async def stats_summary(start: Optional[float] = None, end: Optional[float] = None):
        need_store()
        return stats.summary(*_range(start, end))

    @app.get("/api/stats/timeseries")
    async def stats_timeseries(start: Optional[float] = None, end: Optional[float] = None,
                               bucket: Literal["hour", "day", "month"] = "day"):
        need_store()
        s, e = _range(start, end)
        if bucket == "hour" and e - s > 62 * 86400:
            raise HTTPException(400, "hourly data is limited to 62 days")
        return stats.timeseries(s, e, bucket)

    @app.get("/api/stats/timeline")
    async def stats_timeline(start: Optional[float] = None, end: Optional[float] = None):
        need_store()
        return stats.timeline(*_range(start, end, max_days=31))

    @app.get("/api/events")
    async def events(limit: int = Query(200, ge=1, le=5000), device: Optional[str] = None,
                     start: Optional[float] = None, end: Optional[float] = None):
        need_store()
        return store.recent_events(limit=limit, device_id=device, start=start, end=end)

    # ---- reports ----------------------------------------------------------
    def _filename(start: float, end: float, ext: str) -> str:
        a = datetime.fromtimestamp(start).strftime("%Y-%m-%d")
        b = datetime.fromtimestamp(end - 1).strftime("%Y-%m-%d")
        return f"smarthome-report_{a}_{b}.{ext}" if a != b else f"smarthome-report_{a}.{ext}"

    @app.get("/api/reports/summary.pdf")
    async def report_pdf(start: Optional[float] = None, end: Optional[float] = None):
        need_store()
        from smarthome.report import build_pdf
        s, e = _range(start, end)
        pdf = await asyncio.to_thread(build_pdf, stats, s, e)
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{_filename(s, e, "pdf")}"'})

    @app.get("/api/reports/summary.csv")
    async def report_csv(start: Optional[float] = None, end: Optional[float] = None):
        need_store()
        from smarthome.report import build_csv
        s, e = _range(start, end)
        return Response(build_csv(stats, s, e), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{_filename(s, e, "csv")}"'})

    @app.get("/api/reports/events.csv")
    async def report_events_csv(start: Optional[float] = None, end: Optional[float] = None):
        need_store()
        from smarthome.report import build_events_csv
        s, e = _range(start, end)
        return Response(build_events_csv(store, registry, s, e), media_type="text/csv",
                        headers={"Content-Disposition":
                                 f'attachment; filename="{_filename(s, e, "csv").replace("report", "events")}"'})

    # ---- live updates -----------------------------------------------------
    # ---- voice --------------------------------------------------------------
    @app.get("/api/voice")
    async def voice_info():
        if voice is None:
            return {"enabled": False, "status": "disabled", "wake_word": None}
        return {"enabled": True, "status": voice.status, "wake_word": voice.s.wake_word.replace("_", " ")}

    @app.post("/api/voice/listen")
    async def voice_listen():
        """Mic button: listen for one command now, without the wake word."""
        if voice is None:
            raise HTTPException(503, "voice is not enabled")
        if not voice.listen_now():
            raise HTTPException(409, f"busy ({voice.status})")
        return {"ok": True}

    @app.websocket("/api/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        clients.add(ws)
        try:
            await ws.send_text(json.dumps({"type": "snapshot", **registry.snapshot()}))
            while True:
                await ws.receive_text()  # keepalive; client messages are ignored
        except WebSocketDisconnect:
            pass
        finally:
            clients.discard(ws)

    for bridge in bridges:
        router = bridge.router()
        if router is not None:
            app.include_router(router)

    # ---- web app (built React UI, else the simple legacy page) -------------
    @app.get("/{path:path}", include_in_schema=False)
    async def web(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "not found")
        if (UI_DIST / "index.html").exists():
            candidate = (UI_DIST / path).resolve()
            if path and candidate.is_file() and UI_DIST.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(UI_DIST / "index.html")   # single-page app routes
        return FileResponse(LEGACY_WEB / "index.html")

    return app


async def _safe_send(ws: WebSocket, msg: str, clients: set) -> None:
    try:
        await ws.send_text(msg)
    except Exception:
        clients.discard(ws)
