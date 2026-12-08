import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Power, Send } from "lucide-react";
import { MicButton } from "../components/Voice";
import { api, type AppSettings, type Summary } from "../api";
import { fmtKwh, fmtMoney, fmtW } from "../format";
import { roomOrder, useLive } from "../live";
import { presetPeriod } from "../period";
import { DeviceTile } from "../components/DeviceTile";
import { Stat, toast, useTick } from "../components/ui";

export default function HomePage({ settings }: { settings: AppSettings | null }) {
  const { devices, rooms, loaded } = useLive();
  const [today, setToday] = useState<Summary | null>(null);
  const [text, setText] = useState("");
  const [reply, setReply] = useState<{ text: string; ok: boolean } | null>(null);
  useTick(30000);

  useEffect(() => {
    const load = () => { const p = presetPeriod("today"); api.summary(p.start, p.end).then(setToday).catch(() => {}); };
    load();
    const t = window.setInterval(load, 60000);
    return () => window.clearInterval(t);
  }, []);

  const onNow = devices.filter((d) => d.on && d.available);
  const powerNow = onNow.reduce((s, d) => s + d.watts, 0);
  const cur = settings?.currency ?? today?.currency ?? "₹";

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    try {
      const r = await api.command(text);
      setReply({ text: r.reply, ok: r.ok });
      if (r.ok) setText("");
    } catch (err) {
      setReply({ text: (err as Error).message, ok: false });
    }
  }

  async function allOff(ids: string[]) {
    const results = await Promise.allSettled(ids.map((id) => api.setDevice(id, "off")));
    if (results.some((r) => r.status === "rejected")) toast("Some devices could not be switched off");
  }

  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";

  return (
    <>
      <div className="page-head">
        <div>
          <h1>{greeting}</h1>
          <p>{new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</p>
        </div>
        {onNow.length > 0 && (
          <button className="btn" onClick={() => allOff(onNow.map((d) => d.id))}>
            <Power size={18} /> Turn everything off
          </button>
        )}
      </div>

      <div className="stats">
        <Stat label="On right now" value={onNow.length} unit={`of ${devices.length}`} />
        <Stat label="Power now (estimated)" value={fmtW(powerNow)} />
        <Stat label="Energy today" value={today ? fmtKwh(today.totals.kwh) : "–"} unit="kWh" />
        <Stat label="Cost today" value={today ? fmtMoney(cur, today.totals.cost) : "–"} />
      </div>

      <form className="command section" onSubmit={send} style={{ marginTop: 24 }}>
        <input className="input" value={text} onChange={(e) => setText(e.target.value)}
          placeholder='Type a command — "bedroom ka pankha band karo"' aria-label="Command" />
        <MicButton inline />
        <button className="btn primary"><Send size={18} /> Send</button>
      </form>
      <div className={`reply${reply && !reply.ok ? " err" : ""}`} aria-live="polite">{reply?.text}</div>

      <div className="section">
        {loaded && devices.length === 0 && (
          <div className="card empty">
            <p style={{ marginBottom: 14 }}>No devices yet.</p>
            <Link className="btn primary" to="/setup">Set up your first device</Link>
          </div>
        )}
        {roomOrder(rooms, devices).map(({ room, devices: list }) => {
          const on = list.filter((d) => d.on && d.available);
          return (
            <section className="room" key={room?.id ?? "none"}>
              <div className="section-head">
                <h2>{room?.name ?? "Other"}</h2>
                {on.length > 0 && (
                  <button className="btn ghost sm" onClick={() => allOff(on.map((d) => d.id))}>All off</button>
                )}
              </div>
              <div className="tiles">{list.map((d) => <DeviceTile key={d.id} d={d} />)}</div>
            </section>
          );
        })}
      </div>
    </>
  );
}
