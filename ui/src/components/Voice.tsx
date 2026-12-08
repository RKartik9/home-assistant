// Voice: a full-screen view while the hub listens/thinks/answers, and a mic button to talk without the wake word.
import { useEffect, useRef, useState } from "react";
import { Mic, X } from "lucide-react";
import { api, type VoiceEvent, type VoiceInfo } from "../api";
import { toast } from "./ui";
import { Orb } from "./Orb";

type Phase = "hidden" | "listening" | "thinking" | "speaking" | "closing";

const LABEL: Record<Phase, string> = {
  hidden: "", listening: "Listening", thinking: "Thinking", speaking: "", closing: "",
};

function onVoice(fn: (e: VoiceEvent) => void) {
  const h = (ev: Event) => fn((ev as CustomEvent).detail as VoiceEvent);
  window.addEventListener("hub-voice", h);
  return () => window.removeEventListener("hub-voice", h);
}

export function VoiceOverlay() {
  const [phase, setPhase] = useState<Phase>("hidden");
  const [heard, setHeard] = useState("");
  const [reply, setReply] = useState<{ text: string; ok: boolean } | null>(null);
  const hideTimer = useRef<number>();
  const level = useRef(0);

  useEffect(() => onVoice((e) => {
    if (e.event === "level") {
      level.current = Math.max(level.current, e.level);
      return;
    }
    if (e.event === "heard") {
      setHeard(e.heard);
      return;
    }
    window.clearTimeout(hideTimer.current);
    switch (e.state) {
      case "wake":
      case "recording":
        setHeard("");
        setReply(null);
        setPhase("listening");
        break;
      case "thinking":
        setPhase("thinking");
        break;
      case "speaking":
        if (e.heard) setHeard(e.heard);
        setReply({ text: e.reply ?? "", ok: e.ok !== false });
        setPhase("speaking");
        break;
      case "listening": // back to waiting for the wake word: keep the answer on screen briefly
        setPhase((p) => (p === "hidden" ? p : "closing"));
        hideTimer.current = window.setTimeout(() => setPhase("hidden"), 2200);
        break;
    }
  }), []);

  useEffect(() => {
    if (phase === "hidden") return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setPhase("hidden");
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [phase]);

  if (phase === "hidden") return null;
  const label = LABEL[phase];

  return (
    <div className={`voice-overlay ${phase}`} role="dialog" aria-modal="true" aria-label="Voice assistant">
      <button className="icon-btn voice-close" onClick={() => setPhase("hidden")} aria-label="Close">
        <X size={26} />
      </button>
      <div className="voice-stage">
        <Orb phase={phase === "closing" ? "idle" : phase} level={level} />
        <div className="voice-text" aria-live="polite">
          {label && <div className="voice-label">{label}…</div>}
          {heard && <div className="voice-heard">“{heard}”</div>}
          {reply && <div className={`voice-reply ${reply.ok ? "" : "bad"}`}>{reply.text}</div>}
        </div>
      </div>
    </div>
  );
}

export function MicButton({ inline = false }: { inline?: boolean }) {
  const [info, setInfo] = useState<VoiceInfo | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.voice().then(setInfo).catch(() => setInfo(null)); }, []);
  useEffect(() => onVoice((e) => {
    if (e.event === "state") setBusy(e.state !== "listening");
  }), []);

  if (!info?.enabled) return null;
  const start = async () => {
    try {
      await api.voiceListen();
    } catch (err) {
      toast(String(err instanceof Error ? err.message : err));
    }
  };
  if (inline) {
    return (
      <button type="button" className="btn mic-inline" onClick={start} disabled={busy} aria-label="Talk"
        title={info.wake_word ? `Talk — or just say “${info.wake_word}”` : "Talk"}>
        <Mic size={20} strokeWidth={2} />
      </button>
    );
  }
  return (
    <button className="mic-fab" onClick={start} disabled={busy}
      title={info.wake_word ? `Talk — or just say “${info.wake_word}”` : "Talk"}>
      <Mic size={24} strokeWidth={2} />
      <span>Talk</span>
    </button>
  );
}
