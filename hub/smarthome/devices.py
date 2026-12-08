"""Device registry: the single source of truth every interface talks to.

Voice, the web app, Alexa and Google all call Registry.command(); the MQTT
layer turns that into a relay command and feeds confirmed state back via
Registry.update_state(). Rooms, devices and boards can be added, edited and
removed at runtime (from the web app); changes persist through the Store.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Awaitable, Callable, Literal, Optional

from smarthome.config import DevicesFile

if TYPE_CHECKING:
    from smarthome.store import Store

log = logging.getLogger(__name__)

Action = Literal["on", "off", "toggle"]
DEVICE_TYPES = ("light", "fan", "switch")
SOURCE_WINDOW_S = 5.0   # a state change this soon after a command is attributed to it


class DeviceError(Exception):
    pass


class UnknownDevice(DeviceError):
    pass


class DeviceUnavailable(DeviceError):
    pass


class ConfigError(DeviceError):
    """Invalid change requested from the setup UI/API."""


@dataclass
class Room:
    id: str
    name: str
    aliases: list[str] = field(default_factory=list)
    sort: int = 0

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "aliases": self.aliases, "sort": self.sort}


@dataclass
class Device:
    id: str
    name: str
    type: str                 # light | fan | switch
    room: Optional[str]
    room_name: Optional[str]
    node: str
    channel: int
    aliases: list[str] = field(default_factory=list)
    watts: float = 0.0
    on: Optional[bool] = None  # None = unknown (no state received yet)
    available: bool = False
    since: Optional[float] = None       # when `on` last changed
    last_source: Optional[str] = None   # who caused the last change: ui, voice, alexa, google, switch, ...
    created_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "type": self.type,
            "room": self.room, "room_name": self.room_name,
            "node": self.node, "channel": self.channel,
            "aliases": self.aliases, "watts": self.watts, "on": self.on, "available": self.available,
            "since": self.since, "last_source": self.last_source,
        }


@dataclass
class Node:
    """An ESP32 relay board, known from config or discovered over MQTT."""
    id: str
    name: Optional[str] = None
    channels: int = 8
    online: bool = False
    info: dict = field(default_factory=dict)
    last_seen: Optional[float] = None
    channel_state: dict[int, bool] = field(default_factory=dict)

    def to_dict(self, devices: list[Device]) -> dict:
        assigned = {d.channel: d.id for d in devices if d.node == self.id}
        return {
            "id": self.id, "name": self.name or self.id, "channels": self.channels, "online": self.online,
            "info": self.info, "last_seen": self.last_seen,
            "channel_list": [{"channel": ch, "device_id": assigned.get(ch), "on": self.channel_state.get(ch)}
                             for ch in range(1, self.channels + 1)],
        }


Sender = Callable[[str, int, str], Awaitable[None]]   # (node, channel, "on"|"off"|"toggle")
Listener = Callable[[Device], None]


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s or "device"


class Registry:
    def __init__(self, store: Optional["Store"] = None):
        self.store = store
        self.rooms: dict[str, Room] = {}
        self.devices: dict[str, Device] = {}
        self.node_map: dict[str, Node] = {}
        self._sender: Optional[Sender] = None
        self._listeners: list[Listener] = []
        self._config_listeners: list[Callable[[], None]] = []
        self._pending: dict[str, tuple[str, float]] = {}   # device id -> (source, time of command)
        if store is not None:
            self._load_from_store()

    # ---- construction -----------------------------------------------------
    @classmethod
    def from_config(cls, cfg: DevicesFile) -> "Registry":
        """In-memory registry straight from devices.yaml (used by tests and tools)."""
        from smarthome.store import DEFAULT_WATTS
        reg = cls()
        for i, (rid, r) in enumerate(cfg.rooms.items()):
            reg.rooms[rid] = Room(rid, r.name, list(r.aliases), i)
        for d in cfg.devices:
            reg._put_device(d.id, d.name, d.type, d.room, d.node, d.channel, list(d.aliases),
                            d.watts if d.watts is not None else DEFAULT_WATTS[d.type])
        return reg

    def _load_from_store(self) -> None:
        assert self.store is not None
        for r in self.store.rooms():
            self.rooms[r["id"]] = Room(r["id"], r["name"], r["aliases"], r["sort"])
        for n in self.store.nodes():
            self.node_map[n["id"]] = Node(n["id"], n["name"], n["channels"], False, n["info"], n["last_seen"])
        since = self.store.last_state_change()
        for d in self.store.devices():
            dev = self._put_device(d["id"], d["name"], d["type"], d["room"], d["node"], d["channel"],
                                   d["aliases"], d["watts"], d["created_at"])
            dev.since = since.get(d["id"])

    def _put_device(self, id: str, name: str, type: str, room: Optional[str], node: str, channel: int,
                    aliases: list[str], watts: float, created_at: Optional[float] = None) -> Device:
        dev = Device(id=id, name=name, type=type, room=room,
                     room_name=self.rooms[room].name if room in self.rooms else None,
                     node=node, channel=channel, aliases=aliases, watts=watts,
                     created_at=created_at or time.time())
        n = self.node_map.setdefault(node, Node(node))
        if channel in n.channel_state:
            dev.on = n.channel_state[channel]
        dev.available = n.online and dev.on is not None
        self.devices[id] = dev
        return dev

    # ---- wiring -----------------------------------------------------------
    def set_sender(self, sender: Sender) -> None:
        self._sender = sender

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def subscribe_config(self, listener: Callable[[], None]) -> None:
        """Called after rooms/devices/boards are added, changed or removed."""
        self._config_listeners.append(listener)

    def _emit(self, device: Device) -> None:
        for listener in list(self._listeners):
            try:
                listener(device)
            except Exception:  # a broken listener must not break state updates
                log.exception("state listener failed")

    def _config_changed(self) -> None:
        for listener in list(self._config_listeners):
            try:
                listener()
            except Exception:
                log.exception("config listener failed")

    # ---- queries ----------------------------------------------------------
    @property
    def nodes(self) -> set[str]:
        return set(self.node_map)

    def get(self, device_id: str) -> Device:
        try:
            return self.devices[device_id]
        except KeyError:
            raise UnknownDevice(device_id) from None

    def all(self) -> list[Device]:
        return sorted(self.devices.values(), key=lambda d: (self.rooms[d.room].sort if d.room in self.rooms
                                                            else 1_000_000, d.created_at))

    def device_at(self, node: str, channel: int) -> Optional[Device]:
        for d in self.devices.values():
            if d.node == node and d.channel == channel:
                return d
        return None

    def snapshot(self) -> dict:
        devices = self.all()
        return {
            "devices": [d.to_dict() for d in devices],
            "rooms": [r.to_dict() for r in sorted(self.rooms.values(), key=lambda r: (r.sort, r.name))],
            "nodes": [n.to_dict(devices) for n in sorted(self.node_map.values(), key=lambda n: n.id)],
        }

    # ---- commands (any interface -> relay) --------------------------------
    async def command(self, device_id: str, action: Action, source: str = "api") -> bool:
        """Send on/off/toggle. Returns the expected new state.

        The real state arrives asynchronously from the ESP32 (update_state).
        """
        device = self.get(device_id)
        if not device.available:
            raise DeviceUnavailable(f"{device.name} is offline")
        if self._sender is None:
            raise DeviceUnavailable("hub is not connected to MQTT")
        if action == "toggle":
            target = not bool(device.on)
            action = "on" if target else "off"
        else:
            target = action == "on"
        self._pending[device_id] = (source, time.time())
        await self._sender(device.node, device.channel, action)
        return target

    async def command_channel(self, node: str, channel: int, action: Action) -> None:
        """Drive a raw relay channel (used while setting up, before a device is assigned)."""
        n = self.node_map.get(node)
        if n is None or not n.online:
            raise DeviceUnavailable(f"board {node} is offline")
        if not 1 <= channel <= n.channels:
            raise ConfigError(f"{node} has no channel {channel}")
        if self._sender is None:
            raise DeviceUnavailable("hub is not connected to MQTT")
        d = self.device_at(node, channel)
        if d is not None:
            self._pending[d.id] = ("setup", time.time())
        await self._sender(node, channel, action)

    # ---- state (relay -> everyone) ----------------------------------------
    def update_state(self, node: str, channel: int, on: bool) -> Optional[Device]:
        n = self.node_map.get(node)
        if n is None:
            n = self.node_map[node] = Node(node)
        n.channel_state[channel] = on
        device = self.device_at(node, channel)
        if device is None:
            return None
        changed = device.on != on or not device.available
        if device.on != on:
            device.since = time.time()
            pending = self._pending.pop(device.id, None)
            if pending and time.time() - pending[1] <= SOURCE_WINDOW_S:
                device.last_source = pending[0]
            elif device.on is None or not device.available:
                device.last_source = "sync"      # first state we hear about after (re)connect
            else:
                device.last_source = "switch"    # nobody asked: a wall switch / the board itself
        elif not device.available:
            device.last_source = "sync"
        device.on = on
        device.available = True
        if changed:
            log.info("%s -> %s (%s)", device.name, "ON" if on else "OFF", device.last_source)
            self._emit(device)
        return device

    def set_node_available(self, node: str, available: bool) -> None:
        n = self.node_map.get(node)
        is_new = n is None
        if n is None:
            n = self.node_map[node] = Node(node)
        was = n.online
        n.online = available
        if available:
            n.last_seen = time.time()
        if self.store is not None:
            self.store.upsert_node(node, seen=available)
        for device in self.devices.values():
            if device.node != node:
                continue
            avail = available and device.on is not None
            if device.available != avail:
                device.available = avail
                self._emit(device)
        if is_new or was != available:
            log.info("board %s is %s", node, "online" if available else "offline")
            self._config_changed()

    def update_node_info(self, node: str, info: dict) -> None:
        n = self.node_map.get(node)
        is_new = n is None
        if n is None:
            n = self.node_map[node] = Node(node)
        n.info = info
        n.last_seen = time.time()
        channels = info.get("channels")
        if isinstance(channels, int) and 1 <= channels <= 64:
            n.channels = channels
        if self.store is not None:
            self.store.upsert_node(node, info=info, channels=n.channels)
        if is_new:
            self._config_changed()

    # ---- configuration (setup UI) -----------------------------------------
    def _check_device(self, node: str, channel: int, type: str, room: Optional[str],
                      exclude: Optional[str] = None) -> None:
        if type not in DEVICE_TYPES:
            raise ConfigError(f"type must be one of {', '.join(DEVICE_TYPES)}")
        if room and room not in self.rooms:
            raise ConfigError(f"unknown room '{room}'")
        if not node:
            raise ConfigError("board is required")
        n = self.node_map.get(node)
        max_ch = n.channels if n else 64
        if not 1 <= int(channel) <= max_ch:
            raise ConfigError(f"channel must be 1..{max_ch}")
        other = self.device_at(node, int(channel))
        if other is not None and other.id != exclude:
            raise ConfigError(f"{node} channel {channel} is already used by {other.name}")

    def add_device(self, *, name: str, type: str, node: str, channel: int, room: Optional[str] = None,
                   aliases: Optional[list[str]] = None, watts: Optional[float] = None,
                   id: Optional[str] = None) -> Device:
        from smarthome.store import DEFAULT_WATTS
        name = name.strip()
        if not name:
            raise ConfigError("name is required")
        self._check_device(node, channel, type, room)
        dev_id = slugify(id or name)
        base, i = dev_id, 2
        while dev_id in self.devices:
            dev_id, i = f"{base}_{i}", i + 1
        dev = self._put_device(dev_id, name, type, room or None, node, int(channel),
                               [a.strip() for a in (aliases or []) if a.strip()],
                               float(watts if watts is not None else DEFAULT_WATTS[type]))
        self._persist_device(dev)
        self._config_changed()
        return dev

    def update_device(self, device_id: str, **changes) -> Device:
        dev = self.get(device_id)
        fields = {k: v for k, v in changes.items() if v is not None or k == "room"}
        node = fields.get("node", dev.node)
        channel = int(fields.get("channel", dev.channel))
        type_ = fields.get("type", dev.type)
        room = fields.get("room", dev.room) or None
        self._check_device(node, channel, type_, room, exclude=device_id)
        if "name" in fields:
            if not str(fields["name"]).strip():
                raise ConfigError("name is required")
            dev.name = str(fields["name"]).strip()
        dev.type, dev.room = type_, room
        dev.room_name = self.rooms[room].name if room in self.rooms else None
        if "aliases" in fields:
            dev.aliases = [a.strip() for a in fields["aliases"] if a.strip()]
        if "watts" in fields:
            dev.watts = float(fields["watts"])
        if (node, channel) != (dev.node, dev.channel):
            dev.node, dev.channel = node, channel
            n = self.node_map.setdefault(node, Node(node))
            dev.on = n.channel_state.get(channel)
            dev.available = n.online and dev.on is not None
        self._persist_device(dev)
        self._config_changed()
        return dev

    def remove_device(self, device_id: str) -> None:
        self.get(device_id)
        del self.devices[device_id]
        if self.store is not None:
            self.store.delete_device(device_id)
        self._config_changed()

    def _persist_device(self, dev: Device) -> None:
        if self.store is not None:
            self.store.upsert_device({"id": dev.id, "name": dev.name, "type": dev.type, "room": dev.room,
                                      "node": dev.node, "channel": dev.channel, "aliases": dev.aliases,
                                      "watts": dev.watts, "created_at": dev.created_at})

    def add_room(self, name: str, aliases: Optional[list[str]] = None, id: Optional[str] = None) -> Room:
        name = name.strip()
        if not name:
            raise ConfigError("room name is required")
        rid = slugify(id or name)
        if rid in self.rooms:
            raise ConfigError(f"room '{name}' already exists")
        room = Room(rid, name, [a.strip() for a in (aliases or []) if a.strip()],
                    max((r.sort for r in self.rooms.values()), default=-1) + 1)
        self.rooms[rid] = room
        self._persist_room(room)
        self._config_changed()
        return room

    def update_room(self, room_id: str, name: Optional[str] = None, aliases: Optional[list[str]] = None,
                    sort: Optional[int] = None) -> Room:
        room = self.rooms.get(room_id)
        if room is None:
            raise ConfigError(f"unknown room '{room_id}'")
        if name is not None:
            if not name.strip():
                raise ConfigError("room name is required")
            room.name = name.strip()
            for d in self.devices.values():
                if d.room == room_id:
                    d.room_name = room.name
        if aliases is not None:
            room.aliases = [a.strip() for a in aliases if a.strip()]
        if sort is not None:
            room.sort = sort
        self._persist_room(room)
        self._config_changed()
        return room

    def remove_room(self, room_id: str) -> None:
        if room_id not in self.rooms:
            raise ConfigError(f"unknown room '{room_id}'")
        del self.rooms[room_id]
        for d in self.devices.values():
            if d.room == room_id:
                d.room, d.room_name = None, None
        if self.store is not None:
            self.store.delete_room(room_id)
        self._config_changed()

    def _persist_room(self, room: Room) -> None:
        if self.store is not None:
            self.store.upsert_room(room.to_dict())

    def rename_node(self, node: str, name: str) -> Node:
        n = self.node_map.get(node)
        if n is None:
            raise ConfigError(f"unknown board '{node}'")
        n.name = name.strip() or None
        if self.store is not None:
            self.store.upsert_node(node, name=n.name or "", seen=False)
        self._config_changed()
        return n

    def forget_node(self, node: str) -> None:
        if any(d.node == node for d in self.devices.values()):
            raise ConfigError("remove or move this board's devices first")
        if self.node_map.get(node) and self.node_map[node].online:
            raise ConfigError("board is online; power it off before removing it")
        self.node_map.pop(node, None)
        if self.store is not None:
            self.store.delete_node(node)
        self._config_changed()


async def wait_for_state(registry: Registry, device_id: str, on: bool, timeout: float = 2.0) -> bool:
    """Wait until the relay confirms the expected state. True if confirmed."""
    device = registry.get(device_id)
    if device.on == on:
        return True
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()

    def listener(d: Device) -> None:
        if d.id == device_id and d.on == on and not fut.done():
            fut.set_result(True)

    unsubscribe = registry.subscribe(listener)
    try:
        return await asyncio.wait_for(fut, timeout)
    except asyncio.TimeoutError:
        return False
    finally:
        unsubscribe()
