// Date-range presets in local time. Ranges are [start, end) in epoch seconds.
import type { BucketSize } from "./api";

export type PresetId = "today" | "yesterday" | "7d" | "30d" | "month" | "lastmonth" | "custom";

export interface Period { id: PresetId; start: number; end: number; label: string; }

const day0 = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const sec = (d: Date) => Math.floor(d.getTime() / 1000);
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);

export const PRESETS: { id: Exclude<PresetId, "custom">; label: string }[] = [
  { id: "today", label: "Today" },
  { id: "yesterday", label: "Yesterday" },
  { id: "7d", label: "7 days" },
  { id: "30d", label: "30 days" },
  { id: "month", label: "This month" },
  { id: "lastmonth", label: "Last month" },
];

export function presetPeriod(id: Exclude<PresetId, "custom">, now = new Date()): Period {
  const today = day0(now);
  const label = PRESETS.find((p) => p.id === id)!.label;
  switch (id) {
    case "today": return { id, label, start: sec(today), end: sec(addDays(today, 1)) };
    case "yesterday": return { id, label, start: sec(addDays(today, -1)), end: sec(today) };
    case "7d": return { id, label, start: sec(addDays(today, -6)), end: sec(addDays(today, 1)) };
    case "30d": return { id, label, start: sec(addDays(today, -29)), end: sec(addDays(today, 1)) };
    case "month": {
      const s = new Date(now.getFullYear(), now.getMonth(), 1);
      return { id, label, start: sec(s), end: sec(new Date(now.getFullYear(), now.getMonth() + 1, 1)) };
    }
    case "lastmonth": {
      const s = new Date(now.getFullYear(), now.getMonth() - 1, 1);
      return { id, label, start: sec(s), end: sec(new Date(now.getFullYear(), now.getMonth(), 1)) };
    }
  }
}

export function customPeriod(from: string, to: string): Period | null {
  // from/to are yyyy-mm-dd; `to` is inclusive
  const [fy, fm, fd] = from.split("-").map(Number);
  const [ty, tm, td] = to.split("-").map(Number);
  if (!fy || !ty) return null;
  const s = new Date(fy, fm - 1, fd), e = addDays(new Date(ty, tm - 1, td), 1);
  if (e <= s) return null;
  return { id: "custom", label: "Custom", start: sec(s), end: sec(e) };
}

export const toInputDate = (ts: number) => {
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

export function bucketFor(p: Period): BucketSize {
  const days = (p.end - p.start) / 86400;
  return days <= 2 ? "hour" : days <= 93 ? "day" : "month";
}

export function periodText(p: Period): string {
  const s = new Date(p.start * 1000), e = new Date((p.end - 1) * 1000);
  const o: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
  if (s.toDateString() === e.toDateString()) return s.toLocaleDateString(undefined, { ...o, weekday: "long" });
  return `${s.toLocaleDateString(undefined, o)} – ${e.toLocaleDateString(undefined, { ...o, year: "numeric" })}`;
}
