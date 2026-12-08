import { useEffect, useState } from "react";

export type ThemePref = "system" | "light" | "dark";
type Mode = "light" | "dark";

const mq = () => window.matchMedia("(prefers-color-scheme: dark)");
const resolve = (p: ThemePref): Mode => (p === "system" ? (mq().matches ? "dark" : "light") : p);

function apply(mode: Mode) {
  document.documentElement.dataset.theme = mode;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", mode === "dark" ? "#0e0e0e" : "#f6f6f4");
  window.dispatchEvent(new CustomEvent("themechange", { detail: mode }));
}

export function useThemePref() {
  const [pref, setPref] = useState<ThemePref>(() => (localStorage.getItem("theme") as ThemePref) || "system");
  useEffect(() => {
    localStorage.setItem("theme", pref);
    apply(resolve(pref));
    if (pref !== "system") return;
    const m = mq();
    const on = () => apply(resolve("system"));
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [pref]);
  return [pref, setPref] as const;
}

/** Current light/dark mode, for chart colors that must be real values (SVG attributes). */
export function useMode(): Mode {
  const [mode, setMode] = useState<Mode>(() => (document.documentElement.dataset.theme as Mode) || "light");
  useEffect(() => {
    const on = (e: Event) => setMode((e as CustomEvent<Mode>).detail);
    window.addEventListener("themechange", on);
    return () => window.removeEventListener("themechange", on);
  }, []);
  return mode;
}

// Validated categorical palette (fixed order; color follows the entity, never its rank).
const SERIES = {
  light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
  dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
};
const SEQ = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"];
const SEQ_DARK = ["#16263a", "#1757ac", "#1b64be", "#2370cd", "#338ced", "#6aabf1", "#b6d5f8"];
const OTHER = { light: "#a3a3a3", dark: "#6b6b6b" };

export function chartColors(mode: Mode) {
  return {
    series: SERIES[mode],
    other: OTHER[mode],
    seq: mode === "dark" ? SEQ_DARK : SEQ,
    empty: mode === "dark" ? "#222222" : "#f1f1ef",
    grid: mode === "dark" ? "#303030" : "#e7e7e7",
    axis: mode === "dark" ? "#474747" : "#c2c2c2",
    ink: mode === "dark" ? "#efefef" : "#191919",
    ink2: mode === "dark" ? "#a8a8a8" : "#5f5f5f",
    surface: mode === "dark" ? "#191919" : "#ffffff",
    accent: SERIES[mode][0],
  };
}
