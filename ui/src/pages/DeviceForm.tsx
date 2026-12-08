import { useMemo, useState, type FormEvent } from "react";
import { Power, PowerOff, Trash2 } from "lucide-react";
import { api, type Device, type DeviceType } from "../api";
import { DEFAULT_WATTS, TYPE_LABEL } from "../format";
import { useLive } from "../live";
import { Modal, Segmented, toast } from "../components/ui";
import { DeviceIcon } from "../components/DeviceIcon";

interface Props {
  device?: Device;                       // edit when set, create otherwise
  preset?: { node: string; channel: number };
  onClose: () => void;
}

export function DeviceForm({ device, preset, onClose }: Props) {
  const { nodes, rooms, devices } = useLive();
  const [name, setName] = useState(device?.name ?? "");
  const [type, setType] = useState<DeviceType>(device?.type ?? "light");
  const [room, setRoom] = useState<string>(device?.room ?? rooms[0]?.id ?? "");
  const [newRoom, setNewRoom] = useState("");
  const [node, setNode] = useState(device?.node ?? preset?.node ?? nodes[0]?.id ?? "");
  const [channel, setChannel] = useState<number>(device?.channel ?? preset?.channel ?? 0);
  const [watts, setWatts] = useState(device ? String(device.watts) : "");
  const [aliases, setAliases] = useState((device?.aliases ?? []).join(", "));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const board = nodes.find((n) => n.id === node);
  const freeChannels = useMemo(() => {
    if (!board) return [];
    return board.channel_list.filter((c) => !c.device_id || c.device_id === device?.id).map((c) => c.channel);
  }, [board, device?.id]);
  const ch = freeChannels.includes(channel) ? channel : freeChannels[0] ?? 0;

  async function test(action: "on" | "off") {
    try {
      await api.driveChannel(node, ch, action);
    } catch (e) {
      toast((e as Error).message);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) return setError("Give the device a name.");
    if (!node || !ch) return setError("Pick a board and a free channel.");
    const w = watts.trim() === "" ? null : Number(watts);
    if (w !== null && (!Number.isFinite(w) || w < 0)) return setError("Wattage must be a positive number.");
    setSaving(true);
    try {
      let roomId: string | null = room || null;
      if (room === "__new") {
        if (!newRoom.trim()) { setSaving(false); return setError("Name the new room."); }
        roomId = (await api.createRoom(newRoom.trim())).id;
      }
      const body = {
        name: name.trim(), type, node, channel: ch, room: roomId, watts: w,
        aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean),
      };
      if (device) await api.updateDevice(device.id, body);
      else await api.createDevice(body);
      toast(device ? "Saved" : `${body.name} added — try “turn on ${body.name.toLowerCase()}”`);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (!device) return;
    try {
      await api.deleteDevice(device.id);
      toast(`${device.name} removed`);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const suggested = DEFAULT_WATTS[type];
  const dupName = devices.some((d) => d.id !== device?.id && d.name.toLowerCase() === name.trim().toLowerCase());

  return (
    <Modal title={device ? `Edit ${device.name}` : "Add a device"} onClose={onClose}
      footer={<>
        {device && (confirmDelete
          ? <button className="btn danger" onClick={remove}><Trash2 size={18} /> Confirm remove</button>
          : <button className="btn ghost danger" onClick={() => setConfirmDelete(true)}><Trash2 size={18} /> Remove</button>)}
        <div className="right">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" form="device-form" disabled={saving}>{saving ? "Saving…" : device ? "Save" : "Add device"}</button>
        </div>
      </>}>
      <form id="device-form" className="form-grid" onSubmit={submit}>
        <div className="field full">
          <label htmlFor="f-name">Name</label>
          <input id="f-name" className="input" value={name} onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Balcony Light" autoFocus />
          <span className="hint">{dupName ? "Another device has this name — voice commands may get confused." : "This is what you say: “turn on balcony light”."}</span>
        </div>

        <div className="field full">
          <label>Type</label>
          <Segmented<DeviceType> label="Type" value={type} onChange={setType}
            options={(["light", "fan", "switch"] as DeviceType[]).map((t) => ({
              value: t, label: <><DeviceIcon type={t} size={18} />{TYPE_LABEL[t]}</>,
            }))} />
        </div>

        <div className="field">
          <label htmlFor="f-room">Room</label>
          <select id="f-room" className="select" value={room} onChange={(e) => setRoom(e.target.value)}>
            <option value="">No room</option>
            {rooms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            <option value="__new">+ New room…</option>
          </select>
        </div>
        {room === "__new" ? (
          <div className="field">
            <label htmlFor="f-newroom">New room name</label>
            <input id="f-newroom" className="input" value={newRoom} onChange={(e) => setNewRoom(e.target.value)} placeholder="e.g. Balcony" />
          </div>
        ) : (
          <div className="field">
            <label htmlFor="f-watts">Power rating (watts)</label>
            <input id="f-watts" className="input" inputMode="decimal" value={watts} onChange={(e) => setWatts(e.target.value)}
              placeholder={`${suggested} (typical ${TYPE_LABEL[type].toLowerCase()})`} />
            <span className="hint">Printed on the bulb or fan. Used for the energy estimate.</span>
          </div>
        )}
        {room === "__new" && (
          <div className="field full">
            <label htmlFor="f-watts2">Power rating (watts)</label>
            <input id="f-watts2" className="input" inputMode="decimal" value={watts} onChange={(e) => setWatts(e.target.value)}
              placeholder={`${suggested} (typical ${TYPE_LABEL[type].toLowerCase()})`} />
          </div>
        )}

        <div className="field">
          <label htmlFor="f-board">Board</label>
          <select id="f-board" className="select" value={node} onChange={(e) => setNode(e.target.value)}>
            {nodes.length === 0 && <option value="">No boards found yet</option>}
            {nodes.map((n) => <option key={n.id} value={n.id}>{n.name}{n.online ? "" : " (offline)"}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="f-ch">Relay channel</label>
          <select id="f-ch" className="select" value={ch} onChange={(e) => setChannel(Number(e.target.value))}>
            {freeChannels.length === 0 && <option value={0}>No free channels</option>}
            {freeChannels.map((c) => <option key={c} value={c}>Channel {c}</option>)}
          </select>
        </div>

        <div className="field full">
          <label>Not sure which channel? Switch it and look</label>
          <div style={{ display: "flex", gap: 10 }}>
            <button type="button" className="btn" disabled={!board?.online || !ch} onClick={() => test("on")}><Power size={18} /> Channel {ch || "–"} on</button>
            <button type="button" className="btn" disabled={!board?.online || !ch} onClick={() => test("off")}><PowerOff size={18} /> Off</button>
          </div>
        </div>

        <div className="field full">
          <label htmlFor="f-alias">Other names (optional)</label>
          <input id="f-alias" className="input" value={aliases} onChange={(e) => setAliases(e.target.value)}
            placeholder="balcony batti, बालकनी लाइट" />
          <span className="hint">Comma separated. Extra words voice should recognise, in any language.</span>
        </div>
        {error && <p className="error full">{error}</p>}
      </form>
    </Modal>
  );
}
