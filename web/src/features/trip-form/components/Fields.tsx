"use client";

import { useEffect, useRef, useState } from "react";

import { inr, MONTHS } from "@/shared/lib/format";
import { Icon } from "@/shared/ui/Icon";

/** "03 Jan – 12 Jan 2027" (year shown once when both dates share it). */
function range(startISO: string, endISO: string) {
  const part = (iso: string, withYear: boolean) => {
    const [y, m, d] = iso.split("-").map(Number);
    return `${String(d).padStart(2, "0")} ${MONTHS[m - 1]}${withYear ? ` ${y}` : ""}`;
  };
  const sameYear = startISO.slice(0, 4) === endISO.slice(0, 4);
  return `${part(startISO, !sameYear)} – ${part(endISO, true)}`;
}

export function DatesField({ start, end, days, daysLocked, onStart, onDays }: {
  start: string;
  end: string;
  days: number;
  daysLocked: boolean; // all stops have nights → the length follows from them
  onStart: (iso: string) => void;
  onDays: (n: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div className="field" ref={ref}>
      <span className="label">Dates</span>
      <button type="button" className="box box--button" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen((o) => !o)}>
        <Icon name="calendar" className="box__icon" />
        <span className="num box__main">{start ? range(start, end) : "Pick dates"}</span>
        <span className="num faint">({days} day{days === 1 ? "" : "s"})</span>
      </button>
      {open && (
        <div className="popover" role="dialog" aria-label="Trip dates">
          <label className="field">
            <span>Start date</span>
            <input type="date" value={start} onChange={(e) => onStart(e.target.value)} />
          </label>
          <label className="field">
            <span>Days</span>
            <input
              type="number"
              min={1}
              max={30}
              value={days}
              disabled={daysLocked}
              title={daysLocked ? "Set by the nights at each stop" : undefined}
              onChange={(e) => onDays(Number(e.target.value))}
            />
          </label>
          {daysLocked && <p className="faint small">Trip length comes from the nights you set at each stop.</p>}
          <button type="button" className="btn btn--small" onClick={() => setOpen(false)}>Done</button>
        </div>
      )}
    </div>
  );
}

export function TravelersField({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  return (
    <label className="field">
      <span className="label">Travelers</span>
      <span className="box">
        <Icon name="users" className="box__icon" />
        <select className="box__select" value={value} onChange={(e) => onChange(Number(e.target.value))} aria-label="Travelers">
          {Array.from({ length: 20 }, (_, i) => i + 1).map((n) => (
            <option key={n} value={n}>{n} Traveler{n > 1 ? "s" : ""}</option>
          ))}
        </select>
        <Icon name="chevron" size={14} className="faint" />
      </span>
    </label>
  );
}

const MAX = 500_000;
const STEP = 5_000;
/** Per person per day: under ₹2,500 reads as budget travel, under ₹6,000 moderate, above that luxury. */
const tier = (perDay?: number) => (perDay == null ? null : perDay < 2500 ? 0 : perDay < 6000 ? 1 : 2);

export function BudgetField({ value, perDay, onChange }: {
  value: string; // "" = not set
  perDay?: number;
  onChange: (v: string) => void;
}) {
  const n = value ? Number(value) : 0;
  const t = tier(perDay);
  return (
    <div className="field">
      <span className="label">Total budget</span>
      <span className="budget">
        <span className="budget__read">
          <input
            className="budget__input num"
            inputMode="numeric"
            aria-label="Total budget in rupees"
            value={value ? inr(n) : ""}
            placeholder="Not set"
            onChange={(e) => onChange(e.target.value.replace(/[^\d]/g, "").slice(0, 8))}
          />
          {value && <button type="button" className="btn btn--link small" onClick={() => onChange("")}>Clear</button>}
        </span>
        <input
          type="range"
          className="slider"
          min={0}
          max={MAX}
          step={STEP}
          value={Math.min(n, MAX)}
          aria-label="Total budget slider"
          aria-valuetext={value ? inr(n) : "Not set"}
          style={{ ["--fill" as string]: `${(Math.min(n, MAX) / MAX) * 100}%` }}
          onChange={(e) => onChange(e.target.value === "0" ? "" : e.target.value)}
        />
        <span className="budget__tiers">
          {["Budget", "Moderate", "Luxury"].map((l, i) => (
            <span key={l} className={t === i ? "on" : ""}>{l}</span>
          ))}
        </span>
      </span>
    </div>
  );
}
