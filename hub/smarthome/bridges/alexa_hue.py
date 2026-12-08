"""Local Alexa support by emulating a Hue bridge (v1 API) on the LAN.

An Echo device on the same network sends an SSDP search, finds this "bridge",
and lists every device as a light. "Alexa, turn off bedroom fan" then works
with no Alexa skill, account linking or cloud. The same trick is used by Home
Assistant's emulated_hue and by ha-bridge.

Requirements: the hub must serve HTTP on port 80 (Echo ignores other ports),
and UDP 1900 multicast must reach the PC (same subnet, no client isolation).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import socket
import struct
from typing import Optional

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from smarthome.bridges.base import Bridge
from smarthome.config import AlexaHueSettings
from smarthome.devices import DeviceError, Registry

log = logging.getLogger(__name__)

SSDP_ADDR, SSDP_PORT = "239.255.255.250", 1900


def lan_ip() -> str:
    """The IP other LAN devices use to reach this PC."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))   # no packet is sent
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


class HueEmulator:
    """The Hue HTTP API, as a plain FastAPI app (unit-testable)."""

    def __init__(self, registry: Registry, ip: str, port: int):
        self.registry = registry
        self.ip, self.port = ip, port
        digest = hashlib.sha1(f"smarthome-{ip}".encode()).hexdigest()
        self.serial = digest[:12]
        self.bridge_id = (digest[:6] + "FFFE" + digest[6:12]).upper()
        self.uuid = f"2f402f80-da50-11e1-9b23-{self.serial}"

    @property
    def light_ids(self) -> dict[str, str]:
        """Stable numeric light ids derived from device ids (recomputed: devices can be added from the UI)."""
        ids: dict[str, str] = {}
        used: set[int] = set()
        for d in sorted(self.registry.all(), key=lambda d: d.created_at):
            n = int(hashlib.sha1(d.id.encode()).hexdigest()[:6], 16) % 100000 or 1
            while n in used:
                n += 1
            used.add(n)
            ids[str(n)] = d.id
        return ids

    def light_json(self, light_id: str) -> dict:
        d = self.registry.get(self.light_ids[light_id])
        h = hashlib.sha1(d.id.encode()).hexdigest()
        return {
            "state": {"on": bool(d.on), "bri": 254, "alert": "none", "mode": "homeautomation",
                      "reachable": d.available},
            "type": "Dimmable light", "name": d.name, "modelid": "LWB010",
            "manufacturername": "DIY SmartHome", "productname": "Relay",
            "uniqueid": f"00:17:88:01:{h[0:2]}:{h[2:4]}:{h[4:6]}:{h[6:8]}-0b",
            "swversion": "1.0.0",
        }

    def config_json(self) -> dict:
        mac = ":".join(self.serial[i:i + 2] for i in range(0, 12, 2))
        return {"name": "SmartHome Bridge", "mac": mac, "bridgeid": self.bridge_id,
                "modelid": "BSB002", "apiversion": "1.41.0", "swversion": "1941132080",
                "ipaddress": self.ip, "dhcp": True, "linkbutton": True, "zigbeechannel": 15,
                "datastoreversion": "100", "factorynew": False, "replacesbridgeid": None}

    def description_xml(self) -> str:
        return f"""<?xml version="1.0" encoding="UTF-8" ?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
<specVersion><major>1</major><minor>0</minor></specVersion>
<URLBase>http://{self.ip}:{self.port}/</URLBase>
<device>
<deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>
<friendlyName>SmartHome Bridge ({self.ip})</friendlyName>
<manufacturer>Royal Philips Electronics</manufacturer>
<manufacturerURL>http://www.philips.com</manufacturerURL>
<modelDescription>Philips hue Personal Wireless Lighting</modelDescription>
<modelName>Philips hue bridge 2015</modelName>
<modelNumber>BSB002</modelNumber>
<modelURL>http://www.meethue.com</modelURL>
<serialNumber>{self.serial}</serialNumber>
<UDN>uuid:{self.uuid}</UDN>
</device>
</root>"""

    def ssdp_response(self, st: str) -> bytes:
        return (
            "HTTP/1.1 200 OK\r\n"
            "CACHE-CONTROL: max-age=60\r\n"
            "EXT:\r\n"
            f"LOCATION: http://{self.ip}:{self.port}/description.xml\r\n"
            "SERVER: Linux/3.14.0 UPnP/1.0 IpBridge/1.41.0\r\n"
            f"hue-bridgeid: {self.bridge_id}\r\n"
            f"ST: {st}\r\n"
            f"USN: uuid:{self.uuid}::{st}\r\n\r\n"
        ).encode()

    def app(self) -> FastAPI:
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        def lights() -> dict:
            return {lid: self.light_json(lid) for lid in self.light_ids}

        @app.get("/description.xml")
        async def description():
            return Response(self.description_xml(), media_type="text/xml")

        @app.post("/api")
        async def create_user():
            return [{"success": {"username": "smarthome"}}]

        @app.get("/api/{user}")
        async def full_state(user: str):
            return {"lights": lights(), "groups": {}, "config": self.config_json(), "schedules": {},
                    "scenes": {}, "rules": {}, "sensors": {}, "resourcelinks": {}}

        @app.get("/api/{user}/config")
        async def config(user: str):
            return self.config_json()

        @app.get("/api/{user}/lights")
        async def all_lights(user: str):
            return lights()

        @app.get("/api/{user}/groups")
        async def groups(user: str):
            return {}

        @app.get("/api/{user}/lights/{light_id}")
        async def one_light(user: str, light_id: str):
            if light_id not in self.light_ids:
                return JSONResponse([_err(3, f"/lights/{light_id}", "resource not available")])
            return self.light_json(light_id)

        @app.put("/api/{user}/lights/{light_id}/state")
        async def set_state(user: str, light_id: str, request: Request):
            if light_id not in self.light_ids:
                return JSONResponse([_err(3, f"/lights/{light_id}", "resource not available")])
            try:
                body = json.loads(await request.body() or b"{}")
            except json.JSONDecodeError:
                return JSONResponse([_err(2, "/", "body contains invalid json")])
            if "on" in body:
                on = bool(body["on"])
            elif "bri" in body:
                on = int(body["bri"]) > 0
            else:
                return [{"success": {}}]
            try:
                await self.registry.command(self.light_ids[light_id], "on" if on else "off", "alexa")
            except DeviceError as e:
                return JSONResponse([_err(201, f"/lights/{light_id}/state/on", str(e))])
            out = [{"success": {f"/lights/{light_id}/state/on": on}}]
            if "bri" in body:
                out.append({"success": {f"/lights/{light_id}/state/bri": body["bri"]}})
            return out

        return app


def _err(code: int, address: str, desc: str) -> dict:
    return {"error": {"type": code, "address": address, "description": desc}}


class _SsdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, emulator: HueEmulator):
        self.emulator = emulator
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        text = data.decode("utf-8", "ignore")
        if not text.startswith("M-SEARCH") or "ssdp:discover" not in text:
            return
        st = ""
        for line in text.split("\r\n"):
            if line.lower().startswith("st:"):
                st = line[3:].strip()
        if st in ("ssdp:all", "upnp:rootdevice", "urn:schemas-upnp-org:device:basic:1",
                  "urn:schemas-upnp-org:device:Basic:1"):
            reply_st = "urn:schemas-upnp-org:device:basic:1" if "basic" in st.lower() else st
            assert self.transport is not None
            self.transport.sendto(self.emulator.ssdp_response(reply_st), addr)


class AlexaHueBridge(Bridge):
    name = "alexa_hue"

    def __init__(self, registry: Registry, settings: AlexaHueSettings):
        super().__init__(registry)
        self.s = settings
        self.ip = settings.advertise_ip or lan_ip()
        self.emulator = HueEmulator(registry, self.ip, settings.port)
        self._server: Optional[uvicorn.Server] = None
        self._task: Optional[asyncio.Task] = None
        self._transport = None

    async def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", SSDP_PORT))
        mreq = struct.pack("4s4s", socket.inet_aton(SSDP_ADDR), socket.inet_aton(self.ip))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _SsdpProtocol(self.emulator), sock=sock)

        config = uvicorn.Config(self.emulator.app(), host="0.0.0.0", port=self.s.port,
                                log_level="warning", access_log=False)
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None  # main server owns signals
        self._task = asyncio.create_task(self._server.serve())
        log.info("Alexa (Hue emulation) on http://%s:%s — say 'Alexa, discover devices'",
                 self.ip, self.s.port)

    async def stop(self) -> None:
        if self._transport:
            self._transport.close()
        if self._server:
            self._server.should_exit = True
        if self._task:
            await self._task
