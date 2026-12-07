"use client";

import { useState } from "react";

import { suggestOrder } from "../api/tripApi";
import { newStop, type StopDraft } from "../model/form";

interface Props {
  origin: string;
  stops: StopDraft[];
  onChange: (stops: StopDraft[]) => void;
}

export function StopsEditor({ origin, stops, onChange }: Props) {
  const [ordering, setOrdering] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const update = (id: number, patch: Partial<StopDraft>) => onChange(stops.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  const remove = (id: number) => onChange(stops.length > 1 ? stops.filter((s) => s.id !== id) : [newStop()]);
  const move = (i: number, by: number) => {
    const j = i + by;
    if (j < 0 || j >= stops.length) return;
    const next = [...stops];
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };

  const filled = stops.filter((s) => s.place.trim());

  async function bestOrder() {
    setOrdering(true);
    setNote(null);
    try {
      const r = await suggestOrder(origin, filled.map((s) => s.place.trim()));
      const byPlace = new Map(filled.map((s) => [s.place.trim(), s]));
      const reordered = r.order.map((p) => byPlace.get(p)!).filter(Boolean);
      onChange([...reordered, ...stops.filter((s) => !s.place.trim())]);
      setNote(r.saved_km > 5 ? `Reordered — saves about ${r.saved_km} km of travel.` : "Your order is already the shortest.");
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setOrdering(false);
    }
  }

  return (
    <fieldset className="field stops">
      <legend>
        Where to? <em className="muted">({stops.length > 1 ? "in visiting order" : "leave blank and we'll suggest"})</em>
      </legend>
      <ol className="stops__list">
        {stops.map((s, i) => (
          <li key={s.id} className="stops__row">
            <span className="stops__num" aria-hidden>{i + 1}</span>
            <input
              aria-label={`Stop ${i + 1}`}
              value={s.place}
              onChange={(e) => update(s.id, { place: e.target.value })}
              placeholder={i === 0 ? "e.g. Manali" : "Next stop, e.g. Kasol"}
            />
            <label className="stops__nights">
              <input
                aria-label={`Nights at stop ${i + 1}`}
                inputMode="numeric"
                value={s.nights}
                onChange={(e) => update(s.id, { nights: e.target.value.replace(/[^\d]/g, "").slice(0, 2) })}
                placeholder="auto"
              />
              <span className="muted small">nights</span>
            </label>
            <span className="stops__tools">
              <button type="button" className="icon-btn" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
              <button type="button" className="icon-btn" aria-label="Move down" disabled={i === stops.length - 1} onClick={() => move(i, 1)}>↓</button>
              <button type="button" className="icon-btn" aria-label={`Remove stop ${i + 1}`} onClick={() => remove(s.id)}>✕</button>
            </span>
          </li>
        ))}
      </ol>
      <div className="stops__actions">
        {stops.length < 8 && (
          <button type="button" className="btn btn--small" onClick={() => onChange([...stops, newStop()])}>
            + Add a stop
          </button>
        )}
        {filled.length >= 2 && origin.trim() && (
          <button type="button" className="btn btn--small btn--ghost" onClick={bestOrder} disabled={ordering}>
            {ordering ? "Working out…" : "↻ Suggest best order"}
          </button>
        )}
        {note && <span className="muted small">{note}</span>}
      </div>
    </fieldset>
  );
}
