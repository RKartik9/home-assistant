"""SQLite persistence: rooms, devices, boards (nodes), state history, app settings.

The database is the source of truth for configuration once the hub has run;
config/devices.yaml only seeds it on the very first start.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from smarthome.config import PROJECT_ROOT, DevicesFile

DEFAULT_DB = PROJECT_ROOT / "data" / "smarthome.db"

# Typical rated power when the user hasn't entered one (LED bulb, ceiling fan, socket load)
DEFAULT_WATTS = {"light": 9.0, "fan": 75.0, "switch": 100.0}

DEFAULT_APP_SETTINGS = {
    "home_name": "My Home",
    "tariff_per_kwh": 8.0,
    "currency": "₹",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '[]', sort INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS devices(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL, room TEXT,
  node TEXT NOT NULL, channel INTEGER NOT NULL, aliases TEXT NOT NULL DEFAULT '[]',
  watts REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL, UNIQUE(node, channel));
CREATE TABLE IF NOT EXISTS nodes(
  id TEXT PRIMARY KEY, name TEXT, channels INTEGER NOT NULL DEFAULT 8, info TEXT NOT NULL DEFAULT '{}',
  first_seen REAL, last_seen REAL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, device_id TEXT NOT NULL,
  kind TEXT NOT NULL, value INTEGER, source TEXT);
CREATE INDEX IF NOT EXISTS events_dev_ts ON events(device_id, ts);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def _exec(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, tuple(args))

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, tuple(args)).fetchall()

    # ---- key/value ------------------------------------------------------
    def kv_get(self, key: str, default: Any = None) -> Any:
        rows = self._all("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def kv_set(self, key: str, value: Any) -> None:
        self._exec("INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (key, json.dumps(value)))

    def app_settings(self) -> dict:
        return {**DEFAULT_APP_SETTINGS, **(self.kv_get("app_settings", {}) or {})}

    def save_app_settings(self, values: dict) -> dict:
        merged = {**self.app_settings(), **values}
        self.kv_set("app_settings", merged)
        return merged

    # ---- rooms ------------------------------------------------------------
    def rooms(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "aliases": json.loads(r["aliases"]), "sort": r["sort"]}
                for r in self._all("SELECT * FROM rooms ORDER BY sort, name")]

    def upsert_room(self, room: dict) -> None:
        self._exec("INSERT INTO rooms(id, name, aliases, sort) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                   "name=excluded.name, aliases=excluded.aliases, sort=excluded.sort",
                   (room["id"], room["name"], json.dumps(room.get("aliases", [])), room.get("sort", 0)))

    def delete_room(self, room_id: str) -> None:
        self._exec("UPDATE devices SET room=NULL WHERE room=?", (room_id,))
        self._exec("DELETE FROM rooms WHERE id=?", (room_id,))

    # ---- devices --------------------------------------------------------
    def devices(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "type": r["type"], "room": r["room"], "node": r["node"],
                 "channel": r["channel"], "aliases": json.loads(r["aliases"]), "watts": r["watts"],
                 "created_at": r["created_at"]}
                for r in self._all("SELECT * FROM devices ORDER BY created_at, id")]

    def upsert_device(self, d: dict) -> None:
        self._exec(
            "INSERT INTO devices(id, name, type, room, node, channel, aliases, watts, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, type=excluded.type, "
            "room=excluded.room, node=excluded.node, channel=excluded.channel, aliases=excluded.aliases, "
            "watts=excluded.watts",
            (d["id"], d["name"], d["type"], d.get("room"), d["node"], d["channel"],
             json.dumps(d.get("aliases", [])), float(d.get("watts", 0)), d.get("created_at") or time.time()))

    def delete_device(self, device_id: str) -> None:
        self._exec("DELETE FROM devices WHERE id=?", (device_id,))

    # ---- nodes (ESP32 boards) ---------------------------------------------
    def nodes(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "channels": r["channels"], "info": json.loads(r["info"]),
                 "first_seen": r["first_seen"], "last_seen": r["last_seen"]}
                for r in self._all("SELECT * FROM nodes ORDER BY first_seen, id")]

    def upsert_node(self, node_id: str, *, info: Optional[dict] = None, name: Optional[str] = None,
                    channels: Optional[int] = None, seen: bool = True) -> None:
        now = time.time()
        self._exec("INSERT INTO nodes(id, first_seen, last_seen) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",
                   (node_id, now, now))
        if seen:
            self._exec("UPDATE nodes SET last_seen=? WHERE id=?", (now, node_id))
        if info is not None:
            self._exec("UPDATE nodes SET info=? WHERE id=?", (json.dumps(info), node_id))
        if name is not None:
            self._exec("UPDATE nodes SET name=? WHERE id=?", (name, node_id))
        if channels is not None:
            self._exec("UPDATE nodes SET channels=? WHERE id=?", (int(channels), node_id))

    def delete_node(self, node_id: str) -> None:
        self._exec("DELETE FROM nodes WHERE id=?", (node_id,))

    # ---- history ----------------------------------------------------------
    def add_event(self, device_id: str, kind: str, value: Optional[int] = None,
                  source: Optional[str] = None, ts: Optional[float] = None) -> None:
        self._exec("INSERT INTO events(ts, device_id, kind, value, source) VALUES(?,?,?,?,?)",
                   (ts if ts is not None else time.time(), device_id, kind, value, source))

    def events_between(self, start: float, end: float, device_ids: Optional[list[str]] = None) -> list[dict]:
        """Events in [start, end) plus, per device, the last event before start (to know its state at start)."""
        sql_prev = ("SELECT e.* FROM events e JOIN (SELECT device_id, MAX(id) AS mid FROM events WHERE ts < ? "
                    "GROUP BY device_id) p ON e.id = p.mid")
        rows = self._all(sql_prev, (start,)) + self._all(
            "SELECT * FROM events WHERE ts >= ? AND ts < ? ORDER BY ts, id", (start, end))
        out = [dict(r) for r in rows]
        if device_ids is not None:
            keep = set(device_ids)
            out = [e for e in out if e["device_id"] in keep]
        out.sort(key=lambda e: (e["ts"], e["id"]))
        return out

    def recent_events(self, limit: int = 200, device_id: Optional[str] = None,
                      start: Optional[float] = None, end: Optional[float] = None) -> list[dict]:
        where, args = ["1=1"], []
        if device_id:
            where.append("device_id=?"); args.append(device_id)
        if start is not None:
            where.append("ts>=?"); args.append(start)
        if end is not None:
            where.append("ts<?"); args.append(end)
        args.append(limit)
        return [dict(r) for r in self._all(
            f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY ts DESC, id DESC LIMIT ?", args)]

    def last_events(self) -> dict[str, dict]:
        """The latest event of each device."""
        rows = self._all("SELECT e.* FROM events e JOIN (SELECT device_id, MAX(id) AS mid FROM events "
                         "GROUP BY device_id) p ON e.id = p.mid")
        return {r["device_id"]: dict(r) for r in rows}

    def last_state_change(self) -> dict[str, float]:
        rows = self._all("SELECT device_id, MAX(ts) AS ts FROM events WHERE kind='state' GROUP BY device_id")
        return {r["device_id"]: r["ts"] for r in rows}

    # ---- seeding ----------------------------------------------------------
    def seed_from_yaml(self, cfg: DevicesFile) -> bool:
        """Import devices.yaml once, on an empty database. Returns True if it imported."""
        if self.kv_get("seeded") or self.devices():
            return False
        for i, (rid, room) in enumerate(cfg.rooms.items()):
            self.upsert_room({"id": rid, "name": room.name, "aliases": room.aliases, "sort": i})
        now = time.time()
        for i, d in enumerate(cfg.devices):
            self.upsert_device({**d.model_dump(), "watts": d.watts if d.watts is not None else DEFAULT_WATTS[d.type],
                                "created_at": now + i * 1e-3})
        self.kv_set("seeded", True)
        return True
