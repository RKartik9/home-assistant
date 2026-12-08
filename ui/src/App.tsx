import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { Activity, BarChart3, FileText, House, Monitor, Moon, Settings2, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type AppSettings } from "./api";
import { useLive } from "./live";
import { useThemePref, type ThemePref } from "./theme";
import { Segmented, Toaster } from "./components/ui";
import { MicButton, VoiceOverlay } from "./components/Voice";
import HomePage from "./pages/Home";
import EnergyPage from "./pages/Energy";
import ActivityPage from "./pages/Activity";
import ReportsPage from "./pages/Reports";
import SetupPage from "./pages/Setup";

const NAV = [
  { to: "/", label: "Home", icon: House, end: true },
  { to: "/energy", label: "Energy", icon: BarChart3 },
  { to: "/activity", label: "Activity", icon: Activity },
  { to: "/reports", label: "Reports", icon: FileText },
  { to: "/setup", label: "Setup", icon: Settings2 },
];

export default function App() {
  const { connected, nodes } = useLive();
  const [theme, setTheme] = useThemePref();
  const [settings, setSettings] = useState<AppSettings | null>(null);

  useEffect(() => { api.appSettings().then(setSettings).catch(() => {}); }, []);
  const online = nodes.filter((n) => n.online).length;

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">{settings?.home_name ?? "Home"}<small>Smart home hub</small></div>
        <nav className="nav">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}><Icon size={21} strokeWidth={1.9} />{label}</NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="conn">
            <span className={`dot ${connected ? "ok" : "bad"}`} />
            {connected ? `Hub live · ${online}/${nodes.length} boards` : "Reconnecting…"}
          </div>
          <Segmented<ThemePref> label="Theme" value={theme} onChange={setTheme} options={[
            { value: "light", label: <Sun size={18} aria-label="Light" /> },
            { value: "system", label: <Monitor size={18} aria-label="System" /> },
            { value: "dark", label: <Moon size={18} aria-label="Dark" /> },
          ]} />
        </div>
      </aside>

      <main className="main">
        <Routes>
          <Route path="/" element={<HomePage settings={settings} />} />
          <Route path="/energy" element={<EnergyPage />} />
          <Route path="/activity" element={<ActivityPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/setup" element={<SetupPage settings={settings} onSettings={setSettings}
            theme={theme} onTheme={setTheme} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>

      <nav className="tabbar">
        {NAV.map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end}><Icon size={22} strokeWidth={1.9} />{label}</NavLink>
        ))}
      </nav>
      <MicButton />
      <VoiceOverlay />
      <Toaster />
    </div>
  );
}
