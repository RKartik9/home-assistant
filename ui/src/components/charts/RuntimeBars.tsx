// Ranked horizontal bars: one series, one colour; value at the bar tip.
import type { DeviceStat } from "../../api";
import { fmtHours, fmtKwh } from "../../format";
import { chartColors, useMode } from "../../theme";

export function RuntimeBars({ devices, metric }: { devices: DeviceStat[]; metric: "runtime_h" | "kwh" }) {
  const c = chartColors(useMode());
  const rows = [...devices].sort((a, b) => b[metric] - a[metric]);
  const max = Math.max(...rows.map((r) => r[metric]), 1e-9);
  const fmt = (v: number) => (metric === "runtime_h" ? fmtHours(v) : `${fmtKwh(v)} kWh`);
  if (rows.every((r) => r[metric] === 0)) return <div className="empty">Nothing ran in this period.</div>;
  return (
    <div role="list">
      {rows.map((r) => (
        <div key={r.id} role="listitem" title={`${r.name}: ${fmtHours(r.runtime_h)} on · ${fmtKwh(r.kwh)} kWh · switched on ${r.on_count}×`}
          style={{ display: "grid", gridTemplateColumns: "minmax(110px, 34%) 1fr", alignItems: "center", gap: 14, padding: "7px 0" }}>
          <div style={{ fontSize: "var(--fs-sm)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {r.name}<div className="subtle" style={{ fontSize: "var(--fs-xs)" }}>{r.room_name ?? "No room"}</div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div style={{
              height: 18, width: `${(r[metric] / max) * 78}%`, minWidth: r[metric] > 0 ? 3 : 0,
              background: c.accent, borderRadius: "0 4px 4px 0",
            }} />
            <span className="num" style={{ fontSize: "var(--fs-sm)", fontWeight: 600, whiteSpace: "nowrap" }}>{fmt(r[metric])}</span>
          </div>
        </div>
      ))}
    </div>
  );
}
