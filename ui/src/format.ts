export const fmtKwh = (v: number) =>
  v >= 100 ? `${v.toFixed(0)}` : v >= 10 ? `${v.toFixed(1)}` : `${v.toFixed(2)}`;

export const fmtMoney = (cur: string, v: number) =>
  `${cur}${v.toLocaleString(undefined, { minimumFractionDigits: v >= 1000 ? 0 : 2, maximumFractionDigits: v >= 1000 ? 0 : 2 })}`;

export function fmtHours(h: number): string {
  const m = Math.round(h * 60);
  if (m < 60) return `${m}m`;
  const hh = Math.floor(m / 60);
  if (hh >= 100) return `${hh.toLocaleString()} h`;
  return `${hh}h ${String(m % 60).padStart(2, "0")}m`;
}

export function fmtSince(ts: number | null, now = Date.now() / 1000): string {
  if (!ts) return "";
  const s = Math.max(0, now - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return fmtHours(s / 3600);
  return `${Math.floor(s / 86400)}d`;
}

export const fmtTime = (ts: number) =>
  new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

export const fmtDateTime = (ts: number) =>
  new Date(ts * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export const fmtDate = (ts: number) =>
  new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

export const fmtW = (w: number) => (w >= 1000 ? `${(w / 1000).toFixed(2)} kW` : `${Math.round(w)} W`);

export const SOURCE_LABEL: Record<string, string> = {
  ui: "App", voice: "Voice", text: "Typed", alexa: "Alexa", google: "Google",
  switch: "Wall switch", sync: "Reconnect", setup: "Setup", api: "API",
};

export const TYPE_LABEL = { light: "Light", fan: "Fan", switch: "Switch / socket" } as const;
export const DEFAULT_WATTS = { light: 9, fan: 75, switch: 100 } as const;
