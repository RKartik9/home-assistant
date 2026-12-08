import { useEffect, useState } from "react";
import { api, type Summary, type Timeline as TL, type Timeseries } from "../api";
import { fmtHours, fmtKwh, fmtMoney, fmtW } from "../format";
import { useLive } from "../live";
import { bucketFor, periodText, presetPeriod, type Period } from "../period";
import { PeriodPicker } from "../components/PeriodPicker";
import { Segmented, Stat } from "../components/ui";
import { EnergyChart } from "../components/charts/EnergyChart";
import { RuntimeBars } from "../components/charts/RuntimeBars";
import { Timeline } from "../components/charts/Timeline";
import { Heatmap } from "../components/charts/Heatmap";
import { ShareBar } from "../components/charts/ShareBar";

export default function EnergyPage() {
  const { devices, rooms } = useLive();
  const [period, setPeriod] = useState<Period>(() => presetPeriod("today"));
  const [summary, setSummary] = useState<Summary | null>(null);
  const [ts, setTs] = useState<Timeseries | null>(null);
  const [hourly, setHourly] = useState<Timeseries | null>(null);
  const [timeline, setTimeline] = useState<TL | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState<"runtime_h" | "kwh">("runtime_h");

  const days = (period.end - period.start) / 86400;

  useEffect(() => {
    let stale = false;
    const load = async () => {
      setLoading(true);
      try {
        const [s, t, tl, h] = await Promise.all([
          api.summary(period.start, period.end),
          api.timeseries(period.start, period.end, bucketFor(period)),
          days <= 7.01 ? api.timeline(period.start, period.end) : Promise.resolve(null),
          days >= 6.99 && days <= 62 ? api.timeseries(period.start, period.end, "hour") : Promise.resolve(null),
        ]);
        if (stale) return;
        setSummary(s); setTs(t); setTimeline(tl); setHourly(h); setError(null);
      } catch (e) {
        if (!stale) setError((e as Error).message);
      } finally {
        if (!stale) setLoading(false);
      }
    };
    load();
    const isLive = period.end > Date.now() / 1000;
    const timer = isLive ? window.setInterval(load, 60000) : undefined;
    return () => { stale = true; window.clearInterval(timer); };
  }, [period.start, period.end, days]);

  const cur = summary?.currency ?? "₹";
  const t = summary?.totals;
  const elapsedDays = Math.max(1, Math.min(days, (Math.min(period.end, Date.now() / 1000) - period.start) / 86400));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Energy</h1>
          <p>{periodText(period)} · estimated from each device's wattage and on-time</p>
        </div>
      </div>
      <PeriodPicker value={period} onChange={setPeriod} />
      {error && <p className="error" style={{ marginBottom: 16 }}>{error}</p>}

      <div className={loading && summary ? "loading" : ""}>
        <div className="stats">
          <Stat hero label="Energy used" value={t ? fmtKwh(t.kwh) : "–"} unit="kWh"
            note={t && days > 1 ? `${fmtKwh(t.kwh / elapsedDays)} kWh per day` : undefined} />
          <Stat label="Cost" value={t ? fmtMoney(cur, t.cost) : "–"}
            note={summary ? `at ${fmtMoney(cur, summary.tariff_per_kwh)} per kWh` : undefined} />
          <Stat label="Total run time" value={t ? fmtHours(t.runtime_h) : "–"} note="all devices combined" />
          <Stat label="Switched on" value={t ? t.on_count : "–"} unit="times" />
          <Stat label="Drawing now" value={t ? fmtW(t.power_now_w) : "–"} note={t ? `${t.devices_on_now} devices on` : undefined} />
        </div>

        <div className="section">
          {ts && summary && <EnergyChart ts={ts} devices={devices} rooms={rooms} currency={cur} tariff={summary.tariff_per_kwh} />}
        </div>

        <div className="grid grid-2 section">
          <div className="card">
            <div className="chart-head">
              <div>
                <div className="card-title">{metric === "runtime_h" ? "Run time by device" : "Energy by device"}</div>
                <div className="card-sub">{metric === "runtime_h" ? "How long each relay was on" : "Estimated kWh"}</div>
              </div>
              <Segmented label="Metric" value={metric} onChange={setMetric}
                options={[{ value: "runtime_h", label: "Hours" }, { value: "kwh", label: "kWh" }]} />
            </div>
            {summary && <RuntimeBars devices={summary.devices} metric={metric} />}
          </div>
          <div className="card">
            <div className="card-title">Where the energy goes</div>
            <div className="card-sub" style={{ marginBottom: 18 }}>Share of kWh by device type</div>
            {summary && <ShareBar types={summary.types} />}
            {summary && summary.rooms.length > 0 && (
              <table className="table" style={{ marginTop: 22 }}>
                <thead><tr><th>Room</th><th className="r">Run time</th><th className="r">kWh</th><th className="r">Cost</th></tr></thead>
                <tbody>{[...summary.rooms].sort((a, b) => b.kwh - a.kwh).map((r) => (
                  <tr key={r.id ?? "none"}><td>{r.name}</td><td className="r">{fmtHours(r.runtime_h)}</td>
                    <td className="r">{fmtKwh(r.kwh)}</td><td className="r">{fmtMoney(cur, r.cost)}</td></tr>
                ))}</tbody>
              </table>
            )}
          </div>
        </div>

        {timeline && (
          <div className="card section">
            <div className="card-title">On / off timeline</div>
            <div className="card-sub" style={{ marginBottom: 16 }}>Each bar is a period the device was on</div>
            <Timeline data={timeline} devices={devices} />
          </div>
        )}

        {hourly && (
          <div className="card section">
            <div className="card-title">When you use power</div>
            <div className="card-sub" style={{ marginBottom: 16 }}>Average kWh by weekday and hour</div>
            <Heatmap ts={hourly} devices={devices} />
          </div>
        )}

        {summary && (
          <div className="card section">
            <div className="card-title" style={{ marginBottom: 12 }}>All devices</div>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Device</th><th>Room</th><th className="r">Rated</th><th className="r">Run time</th>
                  <th className="r">Switch-ons</th><th className="r">kWh</th><th className="r">Cost</th><th className="r">Share</th></tr></thead>
                <tbody>{[...summary.devices].sort((a, b) => b.kwh - a.kwh).map((d) => (
                  <tr key={d.id}><td>{d.name}</td><td className="muted">{d.room_name ?? "—"}</td>
                    <td className="r">{d.watts} W</td><td className="r">{fmtHours(d.runtime_h)}</td>
                    <td className="r">{d.on_count}</td><td className="r">{fmtKwh(d.kwh)}</td>
                    <td className="r">{fmtMoney(cur, d.cost)}</td><td className="r">{Math.round(d.share * 100)}%</td></tr>
                ))}</tbody>
                <tfoot><tr><td>Total</td><td /><td /><td className="r">{fmtHours(summary.totals.runtime_h)}</td>
                  <td className="r">{summary.totals.on_count}</td><td className="r">{fmtKwh(summary.totals.kwh)}</td>
                  <td className="r">{fmtMoney(cur, summary.totals.cost)}</td><td /></tr></tfoot>
              </table>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
