"use client";

import { Fragment, useState } from "react";

import { Icon } from "@/shared/ui/Icon";
import { suggestOrder } from "../api/tripApi";
import { newStop, type StopDraft } from "../model/form";
import { statusOf, type PlaceStatus } from "../model/usePlaces";

interface Props {
  origin: string;
  stops: StopDraft[];
  places: Record<string, PlaceStatus>;
  onChange: (stops: StopDraft[]) => void;
}

/** "Assam · 2 nights" (nights only when set; the nights box below says "auto" otherwise), or "Checking…". */
function subtitle(st: PlaceStatus | undefined, nights: string) {
  const n = nights === "" ? "" : ` · ${nights} night${nights === "1" ? "" : "s"}`;
  if (st?.state === "ok") return `${st.place.state ?? "India"}${n}`;
  if (st?.state === "checking") return "Checking…";
  return nights ? `${nights} night${nights === "1" ? "" : "s"}` : "\u00a0";
}

/** The trip as a chain of stop cards: Start → 2 → 3 …, each editable, reorderable and removable. */
export function StopChain({ origin, stops, places, onChange }: Props) {
  const [ordering, setOrdering] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<number | null>(null); // a stop just added: put the cursor in it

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
  const originSt = statusOf(places, origin);

  async function bestOrder() {
    setOrdering(true);
    setNote(null);
    try {
      const r = await suggestOrder(origin, filled.map((s) => s.place.trim()));
      const byPlace = new Map(filled.map((s) => [s.place.trim(), s]));
      onChange([...r.order.map((p) => byPlace.get(p)!).filter(Boolean), ...stops.filter((s) => !s.place.trim())]);
      setNote(r.saved_km > 5 ? `Reordered: saves about ${r.saved_km} km.` : "Your order is already the shortest.");
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setOrdering(false);
    }
  }

  return (
    <fieldset className="field">
      <legend className="label">Destinations &amp; route</legend>
      <ol className="chain">
        <li className={`stopcard stopcard--start${originSt?.state === "missing" ? " stopcard--bad" : ""}`}>
          <span className="stopcard__num">1</span>
          <span className="stopcard__body">
            <span className="stopcard__name">{origin.trim() || <span className="faint">Your start</span>}</span>
            <span className="stopcard__sub">Start</span>
          </span>
        </li>
        {stops.map((s, i) => {
          const st = statusOf(places, s.place);
          const bad = st?.state === "missing";
          return (
            <Fragment key={s.id}>
              <li className="chain__arrow" aria-hidden><Icon name="arrow" size={14} /></li>
              <li className={`stopcard${bad ? " stopcard--bad" : ""}`}>
                <span className="stopcard__num">{i + 2}</span>
                <span className="stopcard__body">
                  <input
                    className="stopcard__input"
                    aria-label={`Stop ${i + 1}`}
                    value={s.place}
                    onChange={(e) => update(s.id, { place: e.target.value })}
                    placeholder={i === 0 ? "e.g. Manali" : "Next stop"}
                    aria-invalid={bad || undefined}
                    ref={(node) => {
                      if (node && s.id === focusId) {
                        node.focus();
                        setFocusId(null);
                      }
                    }}
                  />
                  <span className="stopcard__sub">
                    {bad ? <span className="stopcard__bad">Not found on the map</span> : subtitle(st, s.nights)}
                  </span>
                  <label className="stopcard__nights">
                    <input
                      aria-label={`Nights at stop ${i + 1}`}
                      inputMode="numeric"
                      value={s.nights}
                      onChange={(e) => update(s.id, { nights: e.target.value.replace(/[^\d]/g, "").slice(0, 2) })}
                      placeholder="auto"
                    />
                    <span>nights</span>
                  </label>
                  {bad && st.suggestions.length > 0 && (
                    <span className="stopcard__fix">
                      <span className="faint">Did you mean</span>
                      {st.suggestions.map((sg) => (
                        <button key={sg} type="button" className="chip chip--tiny" onClick={() => update(s.id, { place: sg })}>{sg}</button>
                      ))}
                    </span>
                  )}
                </span>
                <span className="stopcard__tools">
                  <button type="button" className="icon-btn icon-btn--ghost" aria-label={`Move stop ${i + 1} earlier`} disabled={i === 0} onClick={() => move(i, -1)}>
                    <Icon name="left" size={14} />
                  </button>
                  <button type="button" className="icon-btn icon-btn--ghost" aria-label={`Move stop ${i + 1} later`} disabled={i === stops.length - 1} onClick={() => move(i, 1)}>
                    <Icon name="right" size={14} />
                  </button>
                  <button type="button" className="icon-btn icon-btn--ghost" aria-label={`Remove stop ${i + 1}`} onClick={() => remove(s.id)}>
                    <Icon name="close" size={14} />
                  </button>
                </span>
              </li>
            </Fragment>
          );
        })}
        {stops.length < 8 && (
          <li>
            <button type="button" className="stopcard stopcard--add" onClick={() => {
              const s = newStop();
              setFocusId(s.id);
              onChange([...stops, s]);
            }}>
              <Icon name="plus" size={16} /> Add stop
            </button>
          </li>
        )}
      </ol>
      {(filled.length >= 2 && origin.trim()) || note ? (
        <div className="chain__actions">
          {filled.length >= 2 && origin.trim() && (
            <button type="button" className="btn btn--link small" onClick={bestOrder} disabled={ordering}>
              <Icon name="reorder" size={14} /> {ordering ? "Working out…" : "Suggest best order"}
            </button>
          )}
          {note && <span className="faint small">{note}</span>}
        </div>
      ) : null}
    </fieldset>
  );
}
