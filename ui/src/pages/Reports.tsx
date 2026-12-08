import { useEffect, useState } from "react";
import { FileDown, FileSpreadsheet, ListChecks } from "lucide-react";
import { api, type Summary } from "../api";
import { fmtHours, fmtKwh, fmtMoney } from "../format";
import { periodText, presetPeriod, type Period } from "../period";
import { PeriodPicker } from "../components/PeriodPicker";
import { Stat } from "../components/ui";

export default function ReportsPage() {
  const [period, setPeriod] = useState<Period>(() => presetPeriod("month"));
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stale = false;
    api.summary(period.start, period.end).then((s) => { if (!stale) { setSummary(s); setError(null); } })
      .catch((e) => !stale && setError((e as Error).message));
    return () => { stale = true; };
  }, [period.start, period.end]);

  const cur = summary?.currency ?? "₹";
  const days = Math.round((period.end - period.start) / 86400);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Reports</h1>
          <p>Pick a period, check the numbers, then download</p>
        </div>
      </div>
      <PeriodPicker value={period} onChange={setPeriod} presets={["7d", "30d", "month", "lastmonth"]} />
      {error && <p className="error">{error}</p>}

      <div className="card" style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <div className="card-title">{periodText(period)}</div>
          <div className="card-sub">{days} {days === 1 ? "day" : "days"} · {summary?.totals.device_count ?? "–"} devices</div>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <a className="btn primary" href={api.reportUrl("summary.pdf", period.start, period.end)}><FileDown size={18} /> Download PDF</a>
          <a className="btn" href={api.reportUrl("summary.csv", period.start, period.end)}><FileSpreadsheet size={18} /> Summary CSV</a>
          <a className="btn" href={api.reportUrl("events.csv", period.start, period.end)}><ListChecks size={18} /> Activity CSV</a>
        </div>
      </div>

      {summary && (
        <>
          <div className="stats section">
            <Stat hero label="Energy" value={fmtKwh(summary.totals.kwh)} unit="kWh" />
            <Stat label="Cost" value={fmtMoney(cur, summary.totals.cost)} />
            <Stat label="Run time" value={fmtHours(summary.totals.runtime_h)} />
            <Stat label="Switch-ons" value={summary.totals.on_count} />
          </div>
          <div className="card section">
            <div className="card-title" style={{ marginBottom: 12 }}>What the PDF contains</div>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Device</th><th>Room</th><th className="r">Run time</th><th className="r">Switch-ons</th>
                  <th className="r">kWh</th><th className="r">Cost</th></tr></thead>
                <tbody>{[...summary.devices].sort((a, b) => b.kwh - a.kwh).map((d) => (
                  <tr key={d.id}><td>{d.name}</td><td className="muted">{d.room_name ?? "—"}</td>
                    <td className="r">{fmtHours(d.runtime_h)}</td><td className="r">{d.on_count}</td>
                    <td className="r">{fmtKwh(d.kwh)}</td><td className="r">{fmtMoney(cur, d.cost)}</td></tr>
                ))}</tbody>
                <tfoot><tr><td>Total</td><td /><td className="r">{fmtHours(summary.totals.runtime_h)}</td>
                  <td className="r">{summary.totals.on_count}</td><td className="r">{fmtKwh(summary.totals.kwh)}</td>
                  <td className="r">{fmtMoney(cur, summary.totals.cost)}</td></tr></tfoot>
              </table>
            </div>
            <p className="subtle" style={{ marginTop: 14, fontSize: "var(--fs-xs)" }}>
              The PDF also has a daily energy chart and breakdowns by room and device type.
            </p>
          </div>
        </>
      )}
    </>
  );
}
