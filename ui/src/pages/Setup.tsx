import { useEffect, useState, type FormEvent } from "react";
import { Check, Pencil, Plus, Power, Trash2, X } from "lucide-react";
import { api, type AppSettings, type Board, type Device, type Room } from "../api";
import { fmtDateTime, fmtSince } from "../format";
import { useLive } from "../live";
import type { ThemePref } from "../theme";
import { DeviceIcon } from "../components/DeviceIcon";
import { Segmented, toast } from "../components/ui";
import { DeviceForm } from "./DeviceForm";

type FormState = { device?: Device; preset?: { node: string; channel: number } } | null;

export default function SetupPage({ settings, onSettings, theme, onTheme }: {
  settings: AppSettings | null; onSettings: (s: AppSettings) => void; theme: ThemePref; onTheme: (t: ThemePref) => void;
}) {
  const { nodes, devices, rooms } = useLive();
  const [form, setForm] = useState<FormState>(null);
  const fresh = nodes.filter((n) => n.online && !n.channel_list.some((c) => c.device_id));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Setup</h1>
          <p>Boards, devices, rooms and home settings. Changes apply immediately.</p>
        </div>
        <button className="btn primary" onClick={() => setForm({})} disabled={nodes.length === 0}><Plus size={18} /> Add device</button>
      </div>

      {fresh.map((n) => (
        <div className="banner" key={n.id}>
          <div><b>New board found: {n.name}</b><div className="muted">{n.channels} relay channels are free. Name what each one controls.</div></div>
          <button className="btn primary" onClick={() => setForm({ preset: { node: n.id, channel: 1 } })}>Assign channel 1</button>
        </div>
      ))}

      <section>
        <div className="section-head"><h2>Boards</h2></div>
        {nodes.length === 0 && (
          <div className="card">
            <h3>No boards yet</h3>
            <NewBoardHelp />
          </div>
        )}
        <div className="grid">
          {nodes.map((n) => <BoardCard key={n.id} board={n} devices={devices} onEdit={setForm} />)}
        </div>
        {nodes.length > 0 && (
          <details className="card" style={{ marginTop: 14 }}>
            <summary style={{ cursor: "pointer", fontWeight: 600 }}>Adding another board</summary>
            <NewBoardHelp />
          </details>
        )}
      </section>

      <section className="section">
        <div className="section-head"><h2>Rooms</h2></div>
        <RoomsCard rooms={rooms} devices={devices} />
      </section>

      <section className="section">
        <div className="section-head"><h2>Home</h2></div>
        <HomeSettings settings={settings} onSettings={onSettings} theme={theme} onTheme={onTheme} />
      </section>

      {form && <DeviceForm device={form.device} preset={form.preset} onClose={() => setForm(null)} />}
    </>
  );
}

function NewBoardHelp() {
  return (
    <ol className="muted" style={{ margin: "10px 0 0", paddingLeft: 22, lineHeight: 1.8 }}>
      <li>Flash the relay firmware once over USB (same file for every board, no edits).</li>
      <li>Power the board. On your phone, join the Wi-Fi network <b>SmartHome-Setup</b>.</li>
      <li>In the page that opens, pick your home Wi-Fi and enter this hub's IP and MQTT login.</li>
      <li>The board restarts and appears here within a few seconds. Then assign its channels.</li>
    </ol>
  );
}

function BoardCard({ board, devices, onEdit }: { board: Board; devices: Device[]; onEdit: (f: FormState) => void }) {
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(board.name);
  const used = board.channel_list.filter((c) => c.device_id).length;

  async function rename(e: FormEvent) {
    e.preventDefault();
    try { await api.renameBoard(board.id, name); setRenaming(false); } catch (err) { toast((err as Error).message); }
  }
  async function pulse(ch: number) {
    try { await api.driveChannel(board.id, ch, "toggle"); } catch (err) { toast((err as Error).message); }
  }
  async function forget() {
    try { await api.forgetBoard(board.id); toast(`${board.name} removed`); } catch (err) { toast((err as Error).message); }
  }

  return (
    <div className="card">
      <div className="board-head">
        <div>
          {renaming ? (
            <form onSubmit={rename} style={{ display: "flex", gap: 8 }}>
              <input className="input" style={{ height: 40 }} value={name} onChange={(e) => setName(e.target.value)} autoFocus aria-label="Board name" />
              <button className="btn sm icon" aria-label="Save"><Check size={18} /></button>
              <button type="button" className="btn sm icon ghost" onClick={() => setRenaming(false)} aria-label="Cancel"><X size={18} /></button>
            </form>
          ) : (
            <h3 style={{ fontSize: "var(--fs-lg)", display: "flex", alignItems: "center", gap: 8 }}>
              {board.name}
              <button className="btn ghost sm icon" onClick={() => setRenaming(true)} aria-label="Rename board"><Pencil size={16} /></button>
            </h3>
          )}
          <div className="board-meta">
            <span className={`badge ${board.online ? "good" : "bad"}`}><span className={`dot ${board.online ? "ok" : "bad"}`} />{board.online ? "Online" : "Offline"}</span>
            <span>{board.id}</span>
            {board.info.ip && <span>IP {board.info.ip}</span>}
            {board.info.rssi != null && <span>Wi-Fi {board.info.rssi} dBm</span>}
            {board.info.fw && <span>Firmware {board.info.fw}</span>}
            {!board.online && board.last_seen && <span>Last seen {fmtDateTime(board.last_seen)}</span>}
            {board.online && board.info.uptime_s != null && <span>Up {fmtSince(Date.now() / 1000 - board.info.uptime_s)}</span>}
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span className="muted" style={{ fontSize: "var(--fs-sm)" }}>{used} of {board.channels} channels used</span>
          {!board.online && used === 0 && <button className="btn sm danger" onClick={forget}><Trash2 size={16} /> Remove</button>}
        </div>
      </div>

      <div className="channels">
        {board.channel_list.map((c) => {
          const d = devices.find((x) => x.id === c.device_id);
          return (
            <div key={c.channel} className={`channel${d ? "" : " free"}`}>
              <div className={`channel-no${c.on ? " on" : ""}`} title={c.on == null ? "State unknown" : c.on ? "Relay on" : "Relay off"}>{c.channel}</div>
              <div className="channel-body">
                {d ? (
                  <>
                    <div className="channel-name" title={d.name}><span style={{ verticalAlign: "-2px", marginRight: 6, color: "var(--ink-3)" }}><DeviceIcon type={d.type} size={16} /></span>{d.name}</div>
                    <div className="channel-sub">{d.room_name ?? "No room"} · {d.watts} W</div>
                  </>
                ) : (
                  <>
                    <div className="channel-name muted">Free</div>
                    <div className="channel-sub">{c.on == null ? "—" : c.on ? "relay on" : "relay off"}</div>
                  </>
                )}
              </div>
              <div className="channel-actions">
                <button className="btn ghost sm icon" disabled={!board.online} onClick={() => pulse(c.channel)} aria-label={`Toggle channel ${c.channel}`} title="Toggle this relay"><Power size={17} /></button>
                {d
                  ? <button className="btn ghost sm icon" onClick={() => onEdit({ device: d })} aria-label={`Edit ${d.name}`}><Pencil size={17} /></button>
                  : <button className="btn sm" onClick={() => onEdit({ preset: { node: board.id, channel: c.channel } })}>Assign</button>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function RoomsCard({ rooms, devices }: { rooms: Room[]; devices: Device[] }) {
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState({ name: "", aliases: "" });

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    try { await api.createRoom(name.trim()); setName(""); } catch (err) { toast((err as Error).message); }
  }
  async function save(id: string) {
    try {
      await api.updateRoom(id, { name: draft.name, aliases: draft.aliases.split(",").map((a) => a.trim()).filter(Boolean) });
      setEditing(null);
    } catch (err) { toast((err as Error).message); }
  }
  async function remove(r: Room) {
    try { await api.deleteRoom(r.id); toast(`${r.name} removed; its devices now have no room`); } catch (err) { toast((err as Error).message); }
  }

  return (
    <div className="card">
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Room</th><th>Other names</th><th className="r">Devices</th><th /></tr></thead>
          <tbody>
            {rooms.map((r) => editing === r.id ? (
              <tr key={r.id}>
                <td><input className="input" style={{ height: 40 }} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} aria-label="Room name" /></td>
                <td><input className="input" style={{ height: 40 }} value={draft.aliases} onChange={(e) => setDraft({ ...draft, aliases: e.target.value })} aria-label="Other names" placeholder="drawing room, हॉल" /></td>
                <td className="r">{devices.filter((d) => d.room === r.id).length}</td>
                <td className="r" style={{ whiteSpace: "nowrap" }}>
                  <button className="btn sm" onClick={() => save(r.id)}>Save</button>{" "}
                  <button className="btn sm ghost" onClick={() => setEditing(null)}>Cancel</button>
                </td>
              </tr>
            ) : (
              <tr key={r.id}>
                <td style={{ fontWeight: 600 }}>{r.name}</td>
                <td className="muted">{r.aliases.join(", ") || "—"}</td>
                <td className="r">{devices.filter((d) => d.room === r.id).length}</td>
                <td className="r" style={{ whiteSpace: "nowrap" }}>
                  <button className="btn ghost sm icon" aria-label={`Edit ${r.name}`}
                    onClick={() => { setEditing(r.id); setDraft({ name: r.name, aliases: r.aliases.join(", ") }); }}><Pencil size={17} /></button>
                  <button className="btn ghost sm icon danger" aria-label={`Remove ${r.name}`} onClick={() => remove(r)}><Trash2 size={17} /></button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form onSubmit={add} style={{ display: "flex", gap: 10, marginTop: 16 }}>
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="New room, e.g. Balcony" aria-label="New room name" />
        <button className="btn"><Plus size={18} /> Add room</button>
      </form>
    </div>
  );
}

function HomeSettings({ settings, onSettings, theme, onTheme }: {
  settings: AppSettings | null; onSettings: (s: AppSettings) => void; theme: ThemePref; onTheme: (t: ThemePref) => void;
}) {
  const [draft, setDraft] = useState({ home_name: "", tariff: "", currency: "" });
  useEffect(() => {
    if (settings) setDraft({ home_name: settings.home_name, tariff: String(settings.tariff_per_kwh), currency: settings.currency });
  }, [settings]);

  async function save(e: FormEvent) {
    e.preventDefault();
    const tariff = Number(draft.tariff);
    if (!Number.isFinite(tariff) || tariff < 0) return toast("Tariff must be a number");
    try {
      onSettings(await api.saveAppSettings({ home_name: draft.home_name.trim() || "My Home", tariff_per_kwh: tariff, currency: draft.currency }));
      toast("Settings saved");
    } catch (err) { toast((err as Error).message); }
  }

  return (
    <form className="card form-grid" onSubmit={save}>
      <div className="field">
        <label htmlFor="s-name">Home name</label>
        <input id="s-name" className="input" value={draft.home_name} onChange={(e) => setDraft({ ...draft, home_name: e.target.value })} />
      </div>
      <div className="field">
        <label>Theme</label>
        <Segmented<ThemePref> label="Theme" value={theme} onChange={onTheme}
          options={[{ value: "light", label: "Light" }, { value: "system", label: "Automatic" }, { value: "dark", label: "Dark" }]} />
      </div>
      <div className="field">
        <label htmlFor="s-tariff">Electricity price per kWh (unit)</label>
        <input id="s-tariff" className="input" inputMode="decimal" value={draft.tariff} onChange={(e) => setDraft({ ...draft, tariff: e.target.value })} />
        <span className="hint">From your electricity bill. Used for every cost figure and report.</span>
      </div>
      <div className="field">
        <label htmlFor="s-cur">Currency symbol</label>
        <input id="s-cur" className="input" value={draft.currency} maxLength={5} onChange={(e) => setDraft({ ...draft, currency: e.target.value })} />
      </div>
      <div className="full"><button className="btn primary">Save settings</button></div>
    </form>
  );
}
