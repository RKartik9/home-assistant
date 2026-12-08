import { Fan, Lightbulb, Plug } from "lucide-react";
import type { DeviceType } from "../api";

export function DeviceIcon({ type, size = 26 }: { type: DeviceType; size?: number }) {
  const Icon = type === "fan" ? Fan : type === "switch" ? Plug : Lightbulb;
  return <Icon size={size} strokeWidth={1.8} aria-hidden />;
}
