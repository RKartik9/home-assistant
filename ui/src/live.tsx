// Live hub state over a WebSocket: devices, rooms, boards. Reconnects automatically.
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { Board, Device, Room, Snapshot } from "./api";

interface Live extends Snapshot { connected: boolean; loaded: boolean; }

const Ctx = createContext<Live>({ devices: [], rooms: [], nodes: [], connected: false, loaded: false });

export function LiveProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<Live>({ devices: [], rooms: [], nodes: [], connected: false, loaded: false });
  const retry = useRef<number>();

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let ping: number | undefined;

    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws`);
      ws.onopen = () => setState((s) => ({ ...s, connected: true }));
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "snapshot") {
          setState((s) => ({ ...s, devices: msg.devices, rooms: msg.rooms, nodes: msg.nodes, loaded: true }));
        } else if (msg.type === "voice") {
          // High-frequency (mic level): handed to the voice overlay directly, not through React state.
          window.dispatchEvent(new CustomEvent("hub-voice", { detail: msg }));
        } else if (msg.type === "device") {
          const d: Device = msg.device;
          setState((s) => ({
            ...s,
            devices: s.devices.map((x) => (x.id === d.id ? d : x)),
            nodes: s.nodes.map((n): Board => n.id !== d.node ? n : {
              ...n, channel_list: n.channel_list.map((c) => (c.channel === d.channel ? { ...c, on: d.on } : c)),
            }),
          }));
        }
      };
      ws.onclose = () => {
        window.clearInterval(ping);
        setState((s) => ({ ...s, connected: false }));
        if (!closed) retry.current = window.setTimeout(connect, 2000);
      };
      ping = window.setInterval(() => ws?.readyState === 1 && ws.send("ping"), 25000);
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(retry.current);
      window.clearInterval(ping);
      ws?.close();
    };
  }, []);

  return <Ctx.Provider value={state}>{children}</Ctx.Provider>;
}

export const useLive = () => useContext(Ctx);

export function roomOrder(rooms: Room[], devices: Device[]) {
  const groups = rooms.map((r) => ({ room: r as Room | null, devices: devices.filter((d) => d.room === r.id) }));
  const loose = devices.filter((d) => !d.room || !rooms.some((r) => r.id === d.room));
  if (loose.length) groups.push({ room: null, devices: loose });
  return groups.filter((g) => g.devices.length);
}
