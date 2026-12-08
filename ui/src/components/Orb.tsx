// Animated voice orb: soft colour blobs drifting inside a glassy sphere, drawn on a small canvas
// and blurred by CSS (cheap and smooth). Reacts to the live mic level and to the assistant's phase.
import { useEffect, useRef, type MutableRefObject } from "react";

export type OrbPhase = "listening" | "thinking" | "speaking" | "idle";

// [hue-ish colour, orbit radius, orbit speed, size, phase offset]
const BLOBS: [string, number, number, number, number][] = [
  ["40,110,255", 0.30, 0.55, 0.58, 0.0],   // blue
  ["0,200,255", 0.34, -0.42, 0.46, 1.7],   // cyan
  ["130,70,255", 0.28, 0.36, 0.50, 3.1],   // violet
  ["120,245,255", 0.20, -0.68, 0.30, 4.4], // ice
  ["225,110,255", 0.36, 0.25, 0.30, 5.6],  // orchid
  ["15,30,140", 0.40, -0.3, 0.42, 2.4],    // deep navy, for depth
];

const RES = 160; // canvas pixels; the CSS blur hides the low resolution

export function Orb({ phase, level, size = 260 }: {
  phase: OrbPhase;
  level: MutableRefObject<number>;
  size?: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;

  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let t = 0;
    let last = performance.now();
    let energy = 0;   // smoothed mic level
    let spin = 0;     // extra rotation while thinking

    const frame = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const p = phaseRef.current;

      // Mic level only drives the orb while listening; speaking gets a soft synthetic pulse.
      const target = p === "listening" ? level.current
        : p === "speaking" ? 0.35 + 0.25 * Math.sin(now / 160) * Math.sin(now / 410)
        : 0;
      energy += (target - energy) * (target > energy ? 0.35 : 0.08);
      level.current *= 0.88;

      const speed = p === "thinking" ? 1.6 : 0.6 + energy * 2.2;
      t += dt * (reduced ? 0 : speed);
      spin += dt * (p === "thinking" ? 1.4 : 0.15) * (reduced ? 0 : 1);

      // background of the sphere
      const c = RES / 2;
      const bg = ctx.createRadialGradient(c * 0.85, c * 0.75, 0, c, c, c * 1.1);
      bg.addColorStop(0, "#5f8dff");
      bg.addColorStop(0.6, "#2a46e8");
      bg.addColorStop(1, "#141f8c");
      ctx.globalCompositeOperation = "source-over";
      ctx.globalAlpha = 1;
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, RES, RES);

      // drifting colour blobs
      for (const [rgb, orbit, sp, sz, off] of BLOBS) {
        const a = t * sp + off + spin;
        const wob = Math.sin(t * 0.9 + off * 2) * 0.08;
        const r = (orbit + wob) * RES * (1 + energy * 0.35);
        const x = c + Math.cos(a) * r;
        const y = c + Math.sin(a * 1.13) * r;
        const rad = sz * RES * (0.8 + energy * 0.45);
        const g = ctx.createRadialGradient(x, y, 0, x, y, rad);
        g.addColorStop(0, `rgba(${rgb},0.95)`);
        g.addColorStop(0.45, `rgba(${rgb},0.55)`);
        g.addColorStop(1, `rgba(${rgb},0)`);
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, RES, RES);
      }

      if (wrap.current) {
        wrap.current.style.setProperty("--energy", energy.toFixed(3));
      }
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [level]);

  return (
    <div className={`orb2 ${phase}`} ref={wrap} style={{ width: size, height: size }} aria-hidden="true">
      <div className="orb2-glow" />
      <div className="orb2-sphere">
        <canvas ref={canvas} width={RES} height={RES} />
        <div className="orb2-gloss" />
      </div>
    </div>
  );
}
