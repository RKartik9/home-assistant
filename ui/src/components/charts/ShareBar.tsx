// Tall segmented bar: one whole (energy) split by device type.
import type { GroupStat } from "../../api";
import { fmtKwh } from "../../format";
import { chartColors, useMode } from "../../theme";

const NAMES: Record<string, string> = { light: "Lights", fan: "Fans", switch: "Switches & sockets" };
const ORDER = ["light", "fan", "switch"];

export function ShareBar({ types }: { types: GroupStat[] }) {
  const c = chartColors(useMode());
  const total = types.reduce((s, t) => s + t.kwh, 0);
  if (!total) return <div className="empty">No energy used yet.</div>;
  const parts = ORDER.map((k, i) => ({ k, color: c.series[i], v: types.find((t) => t.type === k)?.kwh ?? 0 })).filter((p) => p.v > 0);
  return (
    <div>
      <div style={{ display: "flex", gap: 2, height: 28 }} role="img"
        aria-label={parts.map((p) => `${NAMES[p.k]} ${Math.round((p.v / total) * 100)}%`).join(", ")}>
        {parts.map((p) => {
          const share = p.v / total;
          return (
            <div key={p.k} title={`${NAMES[p.k]}: ${fmtKwh(p.v)} kWh (${Math.round(share * 100)}%)`}
              style={{ flex: share, background: p.color, borderRadius: 4, color: "#fff", fontSize: 13, fontWeight: 650,
                display: "flex", alignItems: "center", paddingLeft: 8, overflow: "hidden", whiteSpace: "nowrap" }}>
              {share >= 0.12 ? `${Math.round(share * 100)}%` : ""}
            </div>
          );
        })}
      </div>
      <div className="legend" style={{ marginTop: 12 }}>
        {parts.map((p) => <span key={p.k}><i style={{ background: p.color }} />{NAMES[p.k]} · {fmtKwh(p.v)} kWh</span>)}
      </div>
    </div>
  );
}
