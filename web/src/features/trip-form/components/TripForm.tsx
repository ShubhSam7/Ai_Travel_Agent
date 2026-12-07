"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Chip } from "@/shared/ui/Chip";
import { inr, niceDate } from "@/shared/lib/format";
import { createPlan } from "../api/tripApi";
import {
  defaultStartDate, EMPTY, example, exampleMulti, filledStops, INTERESTS, nightsFixed, PACES, returnDate, toRequest, tripDays, validate, type FormState,
} from "../model/form";
import { StopsEditor } from "./StopsEditor";
import { SuggestPicker } from "./SuggestPicker";

export function TripForm() {
  const router = useRouter();
  const [f, setF] = useState<FormState>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }));

  // The default date depends on the user's clock and timezone: set it after hydration so the
  // server-rendered HTML and the browser's first render are identical.
  useEffect(() => {
    setF((s) => (s.startDate ? s : { ...s, startDate: defaultStartDate() }));
  }, []);
  const toggleInterest = (k: string) =>
    set("interests", f.interests.includes(k) ? f.interests.filter((i) => i !== k) : [...f.interests, k]);

  const month = f.startDate ? Number(f.startDate.slice(5, 7)) : null;
  const days = tripDays(f);
  const fixedNights = nightsFixed(f);
  const perDay = f.budget && f.travelers && days ? Math.round(Number(f.budget) / f.travelers / days) : undefined;
  const hasStop = filledStops(f).length > 0;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const problem = validate(f);
    if (problem) return setError(problem);
    setError(null);
    setSubmitting(true);
    try {
      const { slug } = await createPlan(toRequest(f));
      router.push(`/p/${slug}`);
    } catch (err) {
      setError((err as Error).message);
      setSubmitting(false);
    }
  }

  return (
    <form className="card form" onSubmit={submit} noValidate>
      <label className="field">
        <span>Starting from</span>
        <input value={f.origin} onChange={(e) => set("origin", e.target.value)} placeholder="Your city, e.g. Pune" autoComplete="address-level2" />
      </label>

      <StopsEditor origin={f.origin} stops={f.stops} onChange={(stops) => set("stops", stops)} />

      {!hasStop && (
        <SuggestPicker
          month={month}
          interests={f.interests}
          budgetPerDay={perDay}
          onPick={(s) => set("stops", [{ ...f.stops[0], place: `${s.place}, ${s.state}` }, ...f.stops.slice(1)])}
        />
      )}

      <div className="form__row form__row--4">
        <label className="field">
          <span>Start date</span>
          <input type="date" value={f.startDate} onChange={(e) => set("startDate", e.target.value)} />
        </label>
        <label className="field">
          <span>Days</span>
          <input
            type="number"
            min={1}
            max={30}
            value={days}
            disabled={fixedNights !== null}
            title={fixedNights !== null ? "Set by the nights at each stop" : undefined}
            onChange={(e) => set("days", Number(e.target.value))}
          />
        </label>
        <label className="field">
          <span>Travellers</span>
          <input type="number" min={1} max={20} value={f.travelers} onChange={(e) => set("travelers", Number(e.target.value))} />
        </label>
        <label className="field">
          <span>Total budget ₹</span>
          <input inputMode="numeric" value={f.budget} onChange={(e) => set("budget", e.target.value.replace(/[^\d]/g, ""))} placeholder="e.g. 40000" />
        </label>
      </div>
      <p className="form__hint muted">
        {f.startDate && days > 0 && `${niceDate(f.startDate)} → ${niceDate(returnDate(f))} · ${days} days`}
        {fixedNights !== null ? " (from nights per stop)" : ""}
        {perDay ? ` · about ${inr(perDay)} per person per day` : ""}
      </p>

      <fieldset className="field">
        <legend>What do you enjoy?</legend>
        <div className="chips">
          {INTERESTS.map((i) => (
            <Chip key={i.key} selected={f.interests.includes(i.key)} onClick={() => toggleInterest(i.key)}>
              {i.label}
            </Chip>
          ))}
        </div>
      </fieldset>

      <fieldset className="field">
        <legend>Pace</legend>
        <div className="segmented" role="radiogroup">
          {PACES.map((p) => (
            <button key={p.key} type="button" role="radio" aria-checked={f.pace === p.key} className={f.pace === p.key ? "on" : ""} onClick={() => set("pace", p.key)}>
              {p.label}
              <small>{p.hint}</small>
            </button>
          ))}
        </div>
      </fieldset>

      {error && <p className="form__error" role="alert">{error}</p>}

      <div className="form__actions">
        <span className="form__examples">
          <button type="button" className="btn btn--ghost btn--small" onClick={() => { setF(example()); setError(null); }}>
            Example: 1 stop
          </button>
          <button type="button" className="btn btn--ghost btn--small" onClick={() => { setF(exampleMulti()); setError(null); }}>
            Example: 2 stops
          </button>
        </span>
        <button type="submit" className="btn btn--primary" disabled={submitting}>
          {submitting ? "Starting…" : "Plan my trip →"}
        </button>
      </div>
    </form>
  );
}
