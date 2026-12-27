"use client";

import { useState } from "react";

import { todayISO } from "@/shared/lib/dates";
import { MONTH_NAMES } from "@/shared/lib/format";

const pad = (n: number) => String(n).padStart(2, "0");

/** Two months side by side (one on phones): tap the first day, then the last. Opens on `month` (1-12) if they named one. */
export function Calendar({ from, to, month: said, onChange }: { from: string; to: string; month?: number | null; onChange: (from: string, to: string) => void }) {
  const today = todayISO();
  const [shown, setShown] = useState(() => { const d = from || today; const m = Number(d.slice(0, 4)) * 12 + Number(d.slice(5, 7)) - 1; return from || !said ? m : m + ((said - 1 - (m % 12) + 12) % 12); });
  const first = Number(today.slice(0, 4)) * 12 + Number(today.slice(5, 7)) - 1;

  const pick = (d: string) => (!from || to || d < from ? onChange(d, "") : onChange(from, d));
  const month = (m: number) => {
    const y = Math.floor(m / 12), k = m % 12, lead = (new Date(y, k, 1).getDay() + 6) % 7, count = new Date(y, k + 1, 0).getDate();
    return (
      <div key={m}>
        <h3>{MONTH_NAMES[k]} {y}</h3>
        <div className="a-g">
          {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => <i key={i} aria-hidden>{d}</i>)}
          {Array.from({ length: lead }, (_, i) => <span key={`b${i}`} />)}
          {Array.from({ length: count }, (_, i) => {
            const d = `${y}-${pad(k + 1)}-${pad(i + 1)}`, cls = d === from ? "a" : d === to ? "b" : to && d > from && d < to ? "in" : "";
            return <button key={d} type="button" disabled={d < today} className={cls} aria-pressed={cls === "a" || cls === "b"} aria-label={`${i + 1} ${MONTH_NAMES[k]} ${y}`} onClick={() => pick(d)}>{i + 1}</button>;
          })}
        </div>
      </div>
    );
  };
  return (
    <>
      <div className="a-cal a-glass">{month(shown)}{month(shown + 1)}</div>
      <div className="a-calf">
        <div className="a-row">
          <button type="button" className="a-chip" disabled={shown <= first} onClick={() => setShown(shown - 1)}>← Earlier</button>
          <button type="button" className="a-chip" onClick={() => setShown(shown + 1)}>Later →</button>
          {from && <button type="button" className="a-chip" onClick={() => onChange("", "")}>Clear dates</button>}
        </div>
      </div>
    </>
  );
}
