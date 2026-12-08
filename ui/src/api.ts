// Typed client for the hub API.

export type DeviceType = "light" | "fan" | "switch";

export interface Device {
  id: string; name: string; type: DeviceType; room: string | null; room_name: string | null;
  node: string; channel: number; aliases: string[]; watts: number;
  on: boolean | null; available: boolean; since: number | null; last_source: string | null;
}
export interface Room { id: string; name: string; aliases: string[]; sort: number; }
export interface ChannelInfo { channel: number; device_id: string | null; on: boolean | null; }
export interface Board {
  id: string; name: string; channels: number; online: boolean; last_seen: number | null;
  info: { ip?: string; rssi?: number; fw?: string; uptime_s?: number; channels?: number };
  channel_list: ChannelInfo[];
}
export interface Snapshot { devices: Device[]; rooms: Room[]; nodes: Board[]; }
export interface AppSettings { home_name: string; tariff_per_kwh: number; currency: string; }

export interface DeviceStat {
  id: string; name: string; type: DeviceType; room: string | null; room_name: string | null; watts: number;
  runtime_h: number; kwh: number; cost: number; on_count: number; share: number;
}
export interface GroupStat { id?: string | null; name?: string; type?: string; runtime_h: number; kwh: number; cost: number; on_count: number; }
export interface Summary {
  start: number; end: number; tariff_per_kwh: number; currency: string; home_name: string;
  totals: { runtime_h: number; kwh: number; cost: number; on_count: number; devices_on_now: number; power_now_w: number; device_count: number };
  devices: DeviceStat[]; rooms: GroupStat[]; types: GroupStat[];
}
export type BucketSize = "hour" | "day" | "month";
export interface Timeseries {
  bucket: BucketSize;
  buckets: { ts: number; label: string }[];
  series: Record<string, { runtime_h: number[]; kwh: number[]; cost: number[] }>;
}
export interface Timeline { start: number; end: number; devices: Record<string, [number, number][]>; }
export interface HubEvent { id: number; ts: number; device_id: string; kind: "state" | "offline" | "gap"; value: number | null; source: string | null; }
export interface CommandReply { reply: string; ok: boolean; heard: string; actions: { device: string; state: string }[]; }
export interface Health { version: string; mqtt_connected: boolean; voice: string; bridges: string[]; }

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      if (typeof j.detail === "string") msg = j.detail;
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: { msg: string }) => d.msg).join(", ");
    } catch { /* not json */ }
    throw new Error(msg);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

const q = (p: Record<string, string | number | undefined>) =>
  "?" + Object.entries(p).filter(([, v]) => v !== undefined).map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");

export interface VoiceInfo { enabled: boolean; status: string; wake_word: string | null }

/** Live voice events from the hub (WebSocket messages with type "voice"). */
export type VoiceEvent =
  | { event: "state"; state: "wake" | "recording" | "thinking" | "speaking" | "listening"; heard?: string; reply?: string; ok?: boolean }
  | { event: "level"; level: number }
  | { event: "heard"; heard: string };

export type DeviceInput = { name: string; type: DeviceType; node: string; channel: number; room: string | null; aliases: string[]; watts: number | null };

export const api = {
  health: () => req<Health>("GET", "/api/health"),
  setDevice: (id: string, action: "on" | "off" | "toggle") => req("POST", `/api/devices/${id}`, { action }),
  command: (text: string) => req<CommandReply>("POST", "/api/command", { text }),
  voice: () => req<VoiceInfo>("GET", "/api/voice"),
  voiceListen: () => req<{ ok: boolean }>("POST", "/api/voice/listen"),

  createDevice: (d: DeviceInput) => req<Device>("POST", "/api/config/devices", d),
  updateDevice: (id: string, d: Partial<DeviceInput>) => req<Device>("PUT", `/api/config/devices/${id}`, d),
  deleteDevice: (id: string) => req<void>("DELETE", `/api/config/devices/${id}`),
  createRoom: (name: string, aliases: string[] = []) => req<Room>("POST", "/api/config/rooms", { name, aliases }),
  updateRoom: (id: string, p: Partial<Pick<Room, "name" | "aliases" | "sort">>) => req<Room>("PUT", `/api/config/rooms/${id}`, p),
  deleteRoom: (id: string) => req<void>("DELETE", `/api/config/rooms/${id}`),
  renameBoard: (id: string, name: string) => req("PUT", `/api/nodes/${id}`, { name }),
  forgetBoard: (id: string) => req<void>("DELETE", `/api/nodes/${id}`),
  driveChannel: (node: string, ch: number, action: "on" | "off" | "toggle") =>
    req("POST", `/api/nodes/${node}/channels/${ch}`, { action }),
  appSettings: () => req<AppSettings>("GET", "/api/app-settings"),
  saveAppSettings: (s: Partial<AppSettings>) => req<AppSettings>("PUT", "/api/app-settings", s),

  summary: (start: number, end: number) => req<Summary>("GET", "/api/stats/summary" + q({ start, end })),
  timeseries: (start: number, end: number, bucket: BucketSize) =>
    req<Timeseries>("GET", "/api/stats/timeseries" + q({ start, end, bucket })),
  timeline: (start: number, end: number) => req<Timeline>("GET", "/api/stats/timeline" + q({ start, end })),
  events: (p: { limit?: number; device?: string; start?: number; end?: number }) =>
    req<HubEvent[]>("GET", "/api/events" + q(p)),
  reportUrl: (kind: "summary.pdf" | "summary.csv" | "events.csv", start: number, end: number) =>
    `/api/reports/${kind}` + q({ start, end }),
};
