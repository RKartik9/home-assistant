import { useState } from "react";
import { PRESETS, customPeriod, presetPeriod, toInputDate, type Period } from "../period";

export function PeriodPicker({ value, onChange, presets = PRESETS.map((p) => p.id) }: {
  value: Period; onChange: (p: Period) => void; presets?: string[];
}) {
  const [from, setFrom] = useState(toInputDate(value.start));
  const [to, setTo] = useState(toInputDate(value.end - 1));
  const custom = value.id === "custom";

  return (
    <div className="filters">
      <div className="seg" role="radiogroup" aria-label="Date range">
        {PRESETS.filter((p) => presets.includes(p.id)).map((p) => (
          <button key={p.id} type="button" role="radio" aria-checked={value.id === p.id}
            className={value.id === p.id ? "active" : ""} onClick={() => onChange(presetPeriod(p.id))}>
            {p.label}
          </button>
        ))}
        <button type="button" role="radio" aria-checked={custom} className={custom ? "active" : ""}
          onClick={() => { const p = customPeriod(from, to); if (p) onChange(p); }}>
          Custom
        </button>
      </div>
      {custom && (
        <>
          <input className="input" type="date" value={from} aria-label="From"
            onChange={(e) => { setFrom(e.target.value); const p = customPeriod(e.target.value, to); if (p) onChange(p); }} />
          <span className="muted">to</span>
          <input className="input" type="date" value={to} aria-label="To"
            onChange={(e) => { setTo(e.target.value); const p = customPeriod(from, e.target.value); if (p) onChange(p); }} />
        </>
      )}
    </div>
  );
}
