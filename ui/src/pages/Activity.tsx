import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { api, type HubEvent } from "../api";
import { SOURCE_LABEL, fmtDateTime } from "../format";
import { useLive } from "../live";
import { periodText, presetPeriod, type Period } from "../period";
import { PeriodPicker } from "../components/PeriodPicker";

function describe(e: HubEvent) {
  if (e.kind === "state") return e.value ? "Turned on" : "Turned off";
  if (e.kind === "offline") return "Went offline";
  return "Hub stopped";
}

export default function ActivityPage() {
  const { devices } = useLive();
  const [period, setPeriod] = useState<Period>(() => presetPeriod("7d"));
  const [device, setDevice] = useState("");
  const [events, setEvents] = useState<HubEvent[] | null>(null);
  const [limit, setLimit] = useState(200);

  useEffect(() => {
    let stale = false;
    const load = () => api.events({ start: period.start, end: period.end, device: device || undefined, limit })
      .then((e) => !stale && setEvents(e)).catch(() => {});
    load();
    const t = window.setInterval(load, 15000);
    return () => { stale = true; window.clearInterval(t); };
  }, [period.start, period.end, device, limit]);

  const name = (id: string) => devices.find((d) => d.id === id)?.name ?? id;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Activity</h1>
          <p>{periodText(period)} · every switch, with who or what did it</p>
        </div>
        <a className="btn" href={api.reportUrl("events.csv", period.start, period.end)}><Download size={18} /> Export CSV</a>
      </div>
      <PeriodPicker value={period} onChange={setPeriod} presets={["today", "yesterday", "7d", "30d", "month"]} />
      <div className="filters" style={{ marginTop: -8 }}>
        <select className="select" style={{ width: "auto", minWidth: 220 }} value={device} onChange={(e) => setDevice(e.target.value)} aria-label="Device">
          <option value="">All devices</option>
          {devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </div>

      <div className="card">
        {events && events.length === 0 && <div className="empty">Nothing happened in this period.</div>}
        {events && events.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>When</th><th>Device</th><th>What</th><th>By</th></tr></thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.id}>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>{fmtDateTime(e.ts)}</td>
                    <td>{name(e.device_id)}</td>
                    <td>
                      <span className={`badge${e.kind === "state" && e.value ? " on" : e.kind !== "state" ? " bad" : ""}`}>{describe(e)}</span>
                    </td>
                    <td className="muted">{e.source ? SOURCE_LABEL[e.source] ?? e.source : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {events && events.length >= limit && (
          <div style={{ textAlign: "center", paddingTop: 16 }}>
            <button className="btn" onClick={() => setLimit((l) => l + 300)}>Show more</button>
          </div>
        )}
      </div>
    </>
  );
}
