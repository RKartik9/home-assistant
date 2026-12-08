import { useState } from "react";
import { api, type Device } from "../api";
import { fmtSince } from "../format";
import { DeviceIcon } from "./DeviceIcon";
import { toast } from "./ui";

export function DeviceTile({ d }: { d: Device }) {
  const [busy, setBusy] = useState(false);
  const state = !d.available ? "Offline" : d.on == null ? "Unknown" : d.on ? "On" : "Off";
  const since = d.available && d.on != null && d.since ? ` · ${fmtSince(d.since)}` : "";

  async function toggle() {
    if (!d.available || busy) return;
    setBusy(true);
    try {
      await api.setDevice(d.id, "toggle");
    } catch (e) {
      toast((e as Error).message);
    } finally {
      window.setTimeout(() => setBusy(false), 400);
    }
  }

  return (
    <button type="button" onClick={toggle} disabled={!d.available}
      className={`tile${d.on && d.available ? " on" : ""}${d.available ? "" : " offline"}${busy ? " busy" : ""}`}
      aria-pressed={!!d.on} aria-label={`${d.name}, ${state}`}>
      <span className="tile-icon"><DeviceIcon type={d.type} /></span>
      <span className={`switch${d.on && d.available ? " on" : ""}`} aria-hidden />
      <span>
        <div className="tile-name">{d.name}</div>
        <div className="tile-state">{state}{since}</div>
      </span>
    </button>
  );
}
