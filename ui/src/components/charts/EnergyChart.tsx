// Energy per time bucket, stacked by room. Colour follows the room (fixed order), never its rank.
import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipProps } from "recharts";
import type { Device, Room, Timeseries } from "../../api";
import { fmtKwh, fmtMoney } from "../../format";
import { chartColors, useMode } from "../../theme";

interface Props { ts: Timeseries; devices: Device[]; rooms: Room[]; currency: string; tariff: number; }

const GAP = 2;

function bucketLabel(iso: string, bucket: Timeseries["bucket"], long = false) {
  const d = new Date(iso);
  if (bucket === "hour") return d.toLocaleTimeString(undefined, { hour: "numeric" }) + (long ? `, ${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })}` : "");
  if (bucket === "month") return d.toLocaleDateString(undefined, { month: long ? "long" : "short", year: long ? "numeric" : undefined });
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", weekday: long ? "short" : undefined });
}

export function EnergyChart({ ts, devices, rooms, currency, tariff }: Props) {
  const mode = useMode();
  const c = chartColors(mode);
  const [table, setTable] = useState(false);

  const { groups, rows } = useMemo(() => {
    // Groups = rooms in their configured order; rooms past the 7th and devices with no room fold into "Other"
    const ordered = [...rooms].sort((a, b) => a.sort - b.sort);
    const named = ordered.slice(0, 7);
    const groups = named.map((r, i) => ({ key: r.id, name: r.name, color: c.series[i] }));
    const groupOf = (d: Device) => (named.some((r) => r.id === d.room) ? d.room! : "__other");
    if (devices.some((d) => groupOf(d) === "__other")) groups.push({ key: "__other", name: "Other", color: c.other });
    const rows = ts.buckets.map((b, i) => {
      const row: Record<string, number | string> = { label: b.label, total: 0 };
      for (const g of groups) row[g.key] = 0;
      for (const d of devices) {
        const v = ts.series[d.id]?.kwh[i] ?? 0;
        row[groupOf(d)] = (row[groupOf(d)] as number) + v;
        row.total = (row.total as number) + v;
      }
      const top = [...groups].reverse().find((g) => (row[g.key] as number) > 0);
      row.__top = top?.key ?? "";
      return row;
    });
    return { groups: groups.filter((g) => rows.some((r) => (r[g.key] as number) > 0)), rows };
  }, [ts, devices, rooms, c.series, c.other]);

  const total = rows.reduce((s, r) => s + (r.total as number), 0);

  const Tip = ({ active, payload }: TooltipProps<number, string>) => {
    if (!active || !payload?.length) return null;
    const row = payload[0].payload as Record<string, number | string>;
    return (
      <div className="chart-tip">
        <div className="t">{bucketLabel(row.label as string, ts.bucket, true)}</div>
        <div className="row" style={{ marginBottom: 6 }}><span>Total</span><b>{fmtKwh(row.total as number)} kWh · {fmtMoney(currency, (row.total as number) * tariff)}</b></div>
        {[...groups].reverse().map((g) => (row[g.key] as number) > 0 && (
          <div className="row" key={g.key}><span><i className="key" style={{ background: g.color }} />{g.name}</span><b>{fmtKwh(row[g.key] as number)}</b></div>
        ))}
      </div>
    );
  };

  // Rounded 4px top on the topmost visible segment only; 2px surface gap between stacked segments.
  const shape = (key: string) => (p: { x: number; y: number; width: number; height: number; payload: Record<string, unknown> }) => {
    const { x, width } = p;
    let { y, height } = p;
    if (!height || height <= 0) return <g />;
    height = Math.max(0, height - GAP);
    y = y + GAP;
    if (p.payload.__top !== key) return <rect x={x} y={y} width={width} height={height} fill={groups.find((g) => g.key === key)?.color} />;
    const r = Math.min(4, height, width / 2);
    const d = `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`;
    return <path d={d} fill={groups.find((g) => g.key === key)?.color} />;
  };

  return (
    <div className="card chart-card">
      <div className="chart-head">
        <div>
          <div className="card-title">Energy over time</div>
          <div className="card-sub">kWh per {ts.bucket}, by room · {fmtKwh(total)} kWh total</div>
        </div>
        <button className="btn ghost sm view-toggle" onClick={() => setTable((t) => !t)}>{table ? "Show chart" : "Show table"}</button>
      </div>
      {groups.length > 1 && !table && (
        <div className="legend" style={{ marginBottom: 8 }}>
          {groups.map((g) => <span key={g.key}><i style={{ background: g.color }} />{g.name}</span>)}
        </div>
      )}
      {total === 0 ? <div className="empty">No energy used in this period yet.</div> : table ? (
        <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
          <table className="table">
            <thead><tr><th>{ts.bucket === "hour" ? "Hour" : ts.bucket === "day" ? "Day" : "Month"}</th>
              {groups.map((g) => <th key={g.key} className="r">{g.name}</th>)}<th className="r">Total kWh</th></tr></thead>
            <tbody>{rows.filter((r) => (r.total as number) > 0).map((r) => (
              <tr key={r.label as string}><td>{bucketLabel(r.label as string, ts.bucket, true)}</td>
                {groups.map((g) => <td key={g.key} className="r">{fmtKwh(r[g.key] as number)}</td>)}
                <td className="r">{fmtKwh(r.total as number)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      ) : (
        <div style={{ height: 300 }}>
          <ResponsiveContainer>
            <BarChart data={rows} margin={{ top: 8, right: 4, bottom: 0, left: -8 }} barCategoryGap="20%">
              <CartesianGrid vertical={false} stroke={c.grid} />
              <XAxis dataKey="label" tickFormatter={(v) => bucketLabel(v, ts.bucket)} tick={{ fill: c.ink2, fontSize: 13 }}
                axisLine={{ stroke: c.axis }} tickLine={false} minTickGap={16} />
              <YAxis tick={{ fill: c.ink2, fontSize: 13 }} axisLine={false} tickLine={false} width={52}
                tickFormatter={(v: number) => (v === 0 ? "0" : v < 1 ? v.toFixed(2) : v.toFixed(1))} />
              <Tooltip content={<Tip />} cursor={{ fill: c.grid, opacity: 0.5 }} />
              {groups.map((g) => (
                <Bar key={g.key} dataKey={g.key} stackId="e" fill={g.color} maxBarSize={24} isAnimationActive={false}
                  shape={shape(g.key) as never} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
