"""Run time, energy and cost from the state history.

Energy is estimated: kWh = rated watts × hours on / 1000. Relays can't measure
power; add an energy meter (e.g. PZEM-004T) for measured values.
"""
from __future__ import annotations

import bisect
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal, Optional

from smarthome.devices import Registry
from smarthome.store import Store

Bucket = Literal["hour", "day", "month"]


def build_intervals(events: list[dict], start: float, end: float,
                    now: Optional[float] = None) -> dict[str, dict]:
    """Per device: list of (on_from, on_to) clipped to [start, end] and the number of switch-ons."""
    now = time.time() if now is None else now
    stop = min(end, now)
    by_dev: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        by_dev[e["device_id"]].append(e)

    out: dict[str, dict] = {}
    for dev_id, evs in by_dev.items():
        evs.sort(key=lambda e: (e["ts"], e["id"]))
        intervals: list[tuple[float, float]] = []
        on_since: Optional[float] = None
        last_state: Optional[int] = None
        on_count = 0
        for e in evs:
            ts = max(e["ts"], start)
            is_on = e["kind"] == "state" and e["value"] == 1
            if is_on:
                if e["ts"] >= start and last_state == 0:
                    on_count += 1
                if on_since is None:
                    on_since = ts
            elif on_since is not None:
                if ts > on_since:
                    intervals.append((on_since, min(ts, stop)))
                on_since = None
            if e["kind"] == "state":
                last_state = e["value"]
        if on_since is not None and stop > on_since:
            intervals.append((on_since, stop))
        out[dev_id] = {"intervals": [(a, b) for a, b in intervals if b > a], "on_count": on_count}
    return out


def bucket_edges(start: float, end: float, bucket: Bucket) -> list[float]:
    """Local-time bucket boundaries covering [start, end]; len = buckets + 1."""
    t = datetime.fromtimestamp(start).astimezone()
    if bucket == "hour":
        t = t.replace(minute=0, second=0, microsecond=0)
    elif bucket == "day":
        t = t.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        t = t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    edges = [t.timestamp()]
    while edges[-1] < end:
        if bucket == "hour":
            t = t + timedelta(hours=1)
        elif bucket == "day":
            t = (t + timedelta(days=1, hours=2)).replace(hour=0)  # robust across DST changes
        else:
            t = (t.replace(day=28) + timedelta(days=4)).replace(day=1)
        edges.append(t.timestamp())
    return edges


def split_into_buckets(intervals: list[tuple[float, float]], edges: list[float]) -> list[float]:
    """Seconds on per bucket."""
    secs = [0.0] * (len(edges) - 1)
    for a, b in intervals:
        i = max(bisect.bisect_right(edges, a) - 1, 0)
        while i < len(secs) and edges[i] < b:
            overlap = min(b, edges[i + 1]) - max(a, edges[i])
            if overlap > 0:
                secs[i] += overlap
            i += 1
    return secs


class Stats:
    def __init__(self, registry: Registry, store: Store):
        self.registry = registry
        self.store = store

    def _intervals(self, start: float, end: float) -> dict[str, dict]:
        ids = list(self.registry.devices)
        return build_intervals(self.store.events_between(start, end, ids), start, end)

    def summary(self, start: float, end: float) -> dict:
        app = self.store.app_settings()
        tariff = float(app["tariff_per_kwh"])
        data = self._intervals(start, end)
        devices, rooms, types = [], defaultdict(lambda: [0.0, 0.0, 0]), defaultdict(lambda: [0.0, 0.0, 0])
        for d in self.registry.all():
            info = data.get(d.id, {"intervals": [], "on_count": 0})
            secs = sum(b - a for a, b in info["intervals"])
            kwh = d.watts * secs / 3600 / 1000
            devices.append({
                "id": d.id, "name": d.name, "type": d.type, "room": d.room, "room_name": d.room_name,
                "watts": d.watts, "runtime_h": secs / 3600, "kwh": kwh, "cost": kwh * tariff,
                "on_count": info["on_count"], "on": d.on, "available": d.available,
            })
            for agg, key in ((rooms, d.room or ""), (types, d.type)):
                agg[key][0] += secs / 3600
                agg[key][1] += kwh
                agg[key][2] += info["on_count"]
        total_kwh = sum(x["kwh"] for x in devices)
        for x in devices:
            x["share"] = x["kwh"] / total_kwh if total_kwh else 0.0
        on_now = [d for d in self.registry.all() if d.on and d.available]
        return {
            "start": start, "end": end, "tariff_per_kwh": tariff, "currency": app["currency"],
            "home_name": app["home_name"],
            "totals": {
                "runtime_h": sum(x["runtime_h"] for x in devices), "kwh": total_kwh, "cost": total_kwh * tariff,
                "on_count": sum(x["on_count"] for x in devices),
                "devices_on_now": len(on_now), "power_now_w": sum(d.watts for d in on_now),
                "device_count": len(devices),
            },
            "devices": devices,
            "rooms": [{"id": rid or None, "name": self.registry.rooms[rid].name if rid in self.registry.rooms
                       else "No room", "runtime_h": v[0], "kwh": v[1], "cost": v[1] * tariff, "on_count": v[2]}
                      for rid, v in rooms.items()],
            "types": [{"type": t, "runtime_h": v[0], "kwh": v[1], "cost": v[1] * tariff, "on_count": v[2]}
                      for t, v in types.items()],
        }

    def timeseries(self, start: float, end: float, bucket: Bucket) -> dict:
        tariff = float(self.store.app_settings()["tariff_per_kwh"])
        edges = bucket_edges(start, end, bucket)
        data = self._intervals(edges[0], edges[-1])
        series = {}
        for d in self.registry.all():
            info = data.get(d.id, {"intervals": []})
            secs = split_into_buckets(info["intervals"], edges)
            kwh = [d.watts * s / 3600 / 1000 for s in secs]
            series[d.id] = {"runtime_h": [s / 3600 for s in secs], "kwh": kwh, "cost": [k * tariff for k in kwh]}
        return {
            "bucket": bucket,
            "buckets": [{"ts": a, "label": datetime.fromtimestamp(a).astimezone().isoformat()} for a in edges[:-1]],
            "series": series,
        }

    def timeline(self, start: float, end: float) -> dict:
        data = self._intervals(start, end)
        return {"start": start, "end": end,
                "devices": {d.id: data.get(d.id, {"intervals": []})["intervals"] for d in self.registry.all()}}
