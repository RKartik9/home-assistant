// On/off timeline: one row per device, a bar for every period the relay was on.
import { useRef, useState } from "react";
import type { Device, Timeline as TL } from "../../api";
import { fmtDateTime, fmtHours, fmtTime } from "../../format";
import { chartColors, useMode } from "../../theme";

export function Timeline({ data, devices }: { data: TL; devices: Device[] }) {
  const c = chartColors(useMode());
  const wrap = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<{ x: number; y: number; text: string; sub: string } | null>(null);
  const span = data.end - data.start;
  const days = span / 86400;
  const pct = (t: number) => ((t - data.start) / span) * 100;

  // Ticks: every 3 h for one day, every day for longer ranges
  const ticks: number[] = [];
  const step = days <= 1.01 ? 3 * 3600 : 86400;
  for (let t = data.start; t < data.end - step / 2; t += step) ticks.push(t);
  const tickLabel = (t: number) => days <= 1.01
    ? new Date(t * 1000).toLocaleTimeString(undefined, { hour: "numeric" })
    : new Date(t * 1000).toLocaleDateString(undefined, { weekday: "short", day: "numeric" });

  const rows = devices.filter((d) => data.devices[d.id]);
  const nowPct = pct(Date.now() / 1000);

  return (
    <div ref={wrap} style={{ position: "relative" }} onMouseLeave={() => setTip(null)}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(110px, 22%) 1fr", gap: 12 }}>
        <div />
        <div style={{ position: "relative", height: 22 }}>
          {ticks.map((t, i) => (
            <span key={t} className="subtle num" style={{
              position: "absolute", left: `${pct(t)}%`, fontSize: 12,
              transform: i === 0 ? "none" : "translateX(-50%)", whiteSpace: "nowrap",
            }}>{tickLabel(t)}</span>
          ))}
        </div>
        {rows.map((d) => {
          const iv = data.devices[d.id];
          const total = iv.reduce((s, [a, b]) => s + (b - a), 0);
          return [
            <div key={d.id + "n"} style={{ fontSize: "var(--fs-sm)", padding: "6px 0", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {d.name}
              <div className="subtle" style={{ fontSize: 12 }}>{total ? `${fmtHours(total / 3600)} on` : "off"}</div>
            </div>,
            <div key={d.id + "t"} style={{ position: "relative", height: 44, borderBottom: `1px solid ${c.grid}` }}>
              {ticks.map((t) => <div key={t} style={{ position: "absolute", left: `${pct(t)}%`, top: 0, bottom: 0, borderLeft: `1px solid ${c.grid}` }} />)}
              {nowPct > 0 && nowPct < 100 && (
                <div style={{ position: "absolute", left: `${nowPct}%`, top: 0, bottom: 0, borderLeft: `1px solid ${c.axis}` }} />
              )}
              {iv.map(([a, b]) => (
                <div key={a} tabIndex={0}
                  onMouseMove={(e) => {
                    const r = wrap.current!.getBoundingClientRect();
                    setTip({ x: e.clientX - r.left, y: e.clientY - r.top, text: `${fmtTime(a)} – ${fmtTime(b)}`, sub: `${d.name} · ${fmtHours((b - a) / 3600)}` });
                  }}
                  onFocus={() => setTip({ x: 0, y: 0, text: `${fmtDateTime(a)} – ${fmtTime(b)}`, sub: d.name })}
                  aria-label={`${d.name} on ${fmtDateTime(a)} to ${fmtTime(b)}`}
                  style={{
                    position: "absolute", top: 12, height: 20, left: `${pct(a)}%`,
                    width: `max(3px, ${pct(b) - pct(a)}%)`, background: c.accent, borderRadius: 4,
                  }} />
              ))}
            </div>,
          ];
        })}
      </div>
      {tip && (
        <div className="chart-tip" style={{ position: "absolute", left: Math.min(tip.x + 12, (wrap.current?.clientWidth ?? 400) - 190), top: tip.y + 12, pointerEvents: "none", zIndex: 5 }}>
          <div className="row"><b>{tip.text}</b></div>
          <div className="t" style={{ margin: "4px 0 0" }}>{tip.sub}</div>
        </div>
      )}
    </div>
  );
}
