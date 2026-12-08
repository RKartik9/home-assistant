// Usage by hour of day × weekday (average kWh). Sequential single-hue ramp.
import { useState } from "react";
import type { Device, Timeseries } from "../../api";
import { fmtKwh } from "../../format";
import { chartColors, useMode } from "../../theme";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function Heatmap({ ts, devices }: { ts: Timeseries; devices: Device[] }) {
  const c = chartColors(useMode());
  const [hover, setHover] = useState<string | null>(null);
  const sum = Array.from({ length: 7 }, () => new Array(24).fill(0));
  const n = Array.from({ length: 7 }, () => new Array(24).fill(0));
  ts.buckets.forEach((b, i) => {
    const d = new Date(b.ts * 1000);
    const wd = (d.getDay() + 6) % 7, h = d.getHours();
    if (b.ts * 1000 > Date.now()) return;
    n[wd][h] += 1;
    for (const dev of devices) sum[wd][h] += ts.series[dev.id]?.kwh[i] ?? 0;
  });
  const avg = sum.map((row, wd) => row.map((v, h) => (n[wd][h] ? v / n[wd][h] : 0)));
  const max = Math.max(...avg.flat(), 1e-9);
  const color = (v: number) => (v <= 0 ? c.empty : c.seq[Math.min(c.seq.length - 1, Math.floor((v / max) * (c.seq.length - 1e-6)))]);

  return (
    <div>
      <div style={{ display: "grid", gridTemplateColumns: "44px repeat(24, minmax(0, 1fr))", gap: 3, alignItems: "center" }}>
        <div />
        {Array.from({ length: 24 }, (_, h) => (
          <div key={h} className="subtle num" style={{ fontSize: 11, textAlign: "center" }}>{h % 3 === 0 ? h : ""}</div>
        ))}
        {DAYS.map((day, wd) => [
          <div key={day} className="subtle" style={{ fontSize: 13 }}>{day}</div>,
          ...avg[wd].map((v, h) => {
            const label = `${day} ${String(h).padStart(2, "0")}:00 · ${fmtKwh(v)} kWh avg`;
            return (
              <div key={`${wd}-${h}`} title={label} tabIndex={-1}
                onMouseEnter={() => setHover(label)} onMouseLeave={() => setHover(null)}
                style={{ aspectRatio: "1", minHeight: 14, borderRadius: 3, background: color(v) }} />
            );
          }),
        ])}
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 12, gap: 12, flexWrap: "wrap" }}>
        <span className="muted" style={{ fontSize: "var(--fs-xs)", minHeight: 20 }}>{hover ?? "Hover a cell for its value. Hours on the top axis."}</span>
        <span className="legend" style={{ alignItems: "center" }}>
          less {c.seq.map((s) => <i key={s} style={{ background: s }} />)} more
        </span>
      </div>
    </div>
  );
}
