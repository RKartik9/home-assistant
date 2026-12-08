"""Google Home bridge: Smart Home (cloud-to-cloud) fulfillment + minimal OAuth.

Google -> https://<your-tunnel>/api/google/fulfillment with intents
SYNC / QUERY / EXECUTE / DISCONNECT. Account linking uses:
  authorize: https://<your-tunnel>/api/google/oauth/authorize   (asks for link_pin)
  token:     https://<your-tunnel>/api/google/oauth/token
See README "Google Home" for the console setup.
"""
from __future__ import annotations

import base64
import hmac
import json
import logging
import secrets
import time
from html import escape
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from smarthome.bridges.base import Bridge
from smarthome.config import PROJECT_ROOT, GoogleHomeSettings
from smarthome.devices import DeviceUnavailable, Registry, UnknownDevice

log = logging.getLogger(__name__)

GOOGLE_TYPES = {
    "light": "action.devices.types.LIGHT",
    "fan": "action.devices.types.FAN",
    "switch": "action.devices.types.SWITCH",
}
ACCESS_TTL = 3600
CODE_TTL = 600


class TokenStore:
    """Tiny JSON-file token store (single household, single user)."""

    def __init__(self, path: Path):
        self.path = path
        self.data = {"codes": {}, "access": {}, "refresh": []}
        if path.exists():
            self.data.update(json.loads(path.read_text()))

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data))
        self.path.chmod(0o600)

    def _purge(self) -> None:
        now = time.time()
        for kind in ("codes", "access"):
            self.data[kind] = {k: exp for k, exp in self.data[kind].items() if exp > now}

    def new_code(self) -> str:
        self._purge()
        code = secrets.token_urlsafe(24)
        self.data["codes"][code] = time.time() + CODE_TTL
        self._save()
        return code

    def use_code(self, code: str) -> bool:
        self._purge()
        ok = self.data["codes"].pop(code, None) is not None
        self._save()
        return ok

    def issue(self, with_refresh: bool) -> dict:
        self._purge()
        access = secrets.token_urlsafe(32)
        self.data["access"][access] = time.time() + ACCESS_TTL
        out = {"token_type": "Bearer", "access_token": access, "expires_in": ACCESS_TTL}
        if with_refresh:
            refresh = secrets.token_urlsafe(32)
            self.data["refresh"].append(refresh)
            out["refresh_token"] = refresh
        self._save()
        return out

    def valid_refresh(self, token: str) -> bool:
        return any(hmac.compare_digest(token, t) for t in self.data["refresh"])

    def valid_access(self, token: str) -> bool:
        exp = self.data["access"].get(token)
        return exp is not None and exp > time.time()

    def revoke_all(self) -> None:
        self.data = {"codes": {}, "access": {}, "refresh": []}
        self._save()


class GoogleHomeBridge(Bridge):
    name = "google_home"

    def __init__(self, registry: Registry, settings: GoogleHomeSettings,
                 token_path: Optional[Path] = None):
        super().__init__(registry)
        self.s = settings
        self.tokens = TokenStore(token_path or PROJECT_ROOT / "data" / "google_tokens.json")
        self.agent_user_id = "smarthome-owner"

    # ---- intent handlers (pure, unit-tested) ------------------------------
    def sync(self, request_id: str) -> dict:
        devices = []
        for d in self.registry.all():
            entry = {
                "id": d.id,
                "type": GOOGLE_TYPES.get(d.type, GOOGLE_TYPES["switch"]),
                "traits": ["action.devices.traits.OnOff"],
                "name": {"name": d.name, "defaultNames": [d.name],
                         "nicknames": [a for a in d.aliases if a.isascii()][:5]},
                "willReportState": False,
                "deviceInfo": {"manufacturer": "DIY", "model": f"esp32-relay ch{d.channel}",
                               "hwVersion": d.node, "swVersion": "1.0"},
            }
            if d.room_name:
                entry["roomHint"] = d.room_name
            devices.append(entry)
        return {"requestId": request_id,
                "payload": {"agentUserId": self.agent_user_id, "devices": devices}}

    def query(self, request_id: str, payload: dict) -> dict:
        out = {}
        for dev in payload.get("devices", []):
            try:
                d = self.registry.get(dev["id"])
                out[d.id] = {"online": d.available, "status": "SUCCESS", "on": bool(d.on)}
            except UnknownDevice:
                out[dev["id"]] = {"status": "ERROR", "errorCode": "deviceNotFound"}
        return {"requestId": request_id, "payload": {"devices": out}}

    async def execute(self, request_id: str, payload: dict) -> dict:
        results = []
        for cmd in payload.get("commands", []):
            for execution in cmd.get("execution", []):
                if execution.get("command") != "action.devices.commands.OnOff":
                    results.append({"ids": [d["id"] for d in cmd.get("devices", [])],
                                    "status": "ERROR", "errorCode": "functionNotSupported"})
                    continue
                on = bool(execution.get("params", {}).get("on"))
                for dev in cmd.get("devices", []):
                    try:
                        target = await self.registry.command(dev["id"], "on" if on else "off", "google")
                        results.append({"ids": [dev["id"]], "status": "SUCCESS",
                                        "states": {"on": target, "online": True}})
                    except UnknownDevice:
                        results.append({"ids": [dev["id"]], "status": "ERROR", "errorCode": "deviceNotFound"})
                    except DeviceUnavailable:
                        results.append({"ids": [dev["id"]], "status": "OFFLINE", "errorCode": "deviceOffline"})
        return {"requestId": request_id, "payload": {"commands": results}}

    async def fulfill(self, body: dict) -> dict:
        request_id = body.get("requestId", "")
        out: dict = {"requestId": request_id, "payload": {}}
        for inp in body.get("inputs", []):
            intent = inp.get("intent")
            if intent == "action.devices.SYNC":
                out = self.sync(request_id)
            elif intent == "action.devices.QUERY":
                out = self.query(request_id, inp.get("payload", {}))
            elif intent == "action.devices.EXECUTE":
                out = await self.execute(request_id, inp.get("payload", {}))
            elif intent == "action.devices.DISCONNECT":
                self.tokens.revoke_all()
                out = {}
        return out

    # ---- HTTP -----------------------------------------------------------
    def _valid_redirect(self, uri: str) -> bool:
        pid = self.s.project_id
        return any(uri.startswith(f"https://{host}/r/{pid}")
                   for host in ("oauth-redirect.googleusercontent.com",
                                "oauth-redirect-sandbox.googleusercontent.com"))

    def _check_client(self, client_id: str, client_secret: str) -> bool:
        return (hmac.compare_digest(client_id, self.s.client_id)
                and bool(self.s.client_secret)
                and hmac.compare_digest(client_secret, self.s.client_secret))

    def router(self) -> APIRouter:
        r = APIRouter(prefix="/api/google")

        @r.post("/fulfillment")
        async def fulfillment(request: Request):
            auth = request.headers.get("authorization", "")
            if not auth.lower().startswith("bearer ") or not self.tokens.valid_access(auth[7:].strip()):
                raise HTTPException(status_code=401, detail="invalid token")
            body = await request.json()
            log.info("google intent: %s", [i.get("intent") for i in body.get("inputs", [])])
            return JSONResponse(await self.fulfill(body))

        @r.get("/oauth/authorize", response_class=HTMLResponse)
        async def authorize_form(client_id: str = "", redirect_uri: str = "", state: str = "",
                                 response_type: str = "code"):
            if client_id != self.s.client_id or not self._valid_redirect(redirect_uri):
                raise HTTPException(status_code=400, detail="invalid client or redirect_uri")
            return f"""<!doctype html><meta name=viewport content="width=device-width">
<title>Link Smart Home</title><body style="font-family:sans-serif;max-width:360px;margin:40px auto">
<h2>Link your DIY smart home to Google</h2>
<form method=post><input type=hidden name=client_id value="{escape(client_id)}">
<input type=hidden name=redirect_uri value="{escape(redirect_uri)}">
<input type=hidden name=state value="{escape(state)}">
<label>Link PIN <input name=pin type=password inputmode=numeric autofocus></label>
<button>Link</button></form></body>"""

        @r.post("/oauth/authorize")
        async def authorize_submit(request: Request):
            form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
            if (form.get("client_id") != self.s.client_id
                    or not self._valid_redirect(form.get("redirect_uri", ""))):
                raise HTTPException(status_code=400, detail="invalid client or redirect_uri")
            if not self.s.link_pin or not hmac.compare_digest(form.get("pin", ""), self.s.link_pin):
                raise HTTPException(status_code=403, detail="wrong PIN")
            query = urlencode({"code": self.tokens.new_code(), "state": form.get("state", "")})
            return RedirectResponse(f"{form['redirect_uri']}?{query}", status_code=303)

        @r.post("/oauth/token")
        async def token(request: Request):
            form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
            client_id, client_secret = form.get("client_id", ""), form.get("client_secret", "")
            auth = request.headers.get("authorization", "")
            if auth.lower().startswith("basic "):
                client_id, _, client_secret = base64.b64decode(auth[6:]).decode().partition(":")
            if not self._check_client(client_id, client_secret):
                return JSONResponse({"error": "invalid_client"}, status_code=400)
            grant = form.get("grant_type")
            if grant == "authorization_code" and self.tokens.use_code(form.get("code", "")):
                return self.tokens.issue(with_refresh=True)
            if grant == "refresh_token" and self.tokens.valid_refresh(form.get("refresh_token", "")):
                return self.tokens.issue(with_refresh=False)
            return JSONResponse({"error": "invalid_grant"}, status_code=400)

        return r
