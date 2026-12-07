"use client";

import { useState } from "react";

import { MONTHS } from "@/shared/lib/format";
import { fetchSuggestions, type Suggestion } from "../api/tripApi";

interface Props {
  month: number | null; // null until the start date is known (set after mount)
  interests: string[];
  budgetPerDay?: number;
  onPick: (s: Suggestion) => void;
}

export function SuggestPicker({ month, interests, budgetPerDay, onPick }: Props) {
  const [items, setItems] = useState<Suggestion[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    if (!month) return;
    setLoading(true);
    setError(null);
    try {
      setItems(await fetchSuggestions(month, interests, budgetPerDay));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="suggest">
      <button type="button" className="btn btn--ghost" onClick={load} disabled={loading || !month}>
        {loading ? "Thinking…" : `✨ Suggest places${month ? ` for ${MONTHS[month - 1]}` : ""}`}
      </button>
      {error && <p className="form__error">{error}</p>}
      {items && (
        <ul className="suggest__list">
          {items.map((s) => (
            <li key={s.name}>
              <button type="button" className="suggest__item" onClick={() => onPick(s)}>
                <span className="suggest__name">{s.name}</span>
                <span className="suggest__state">{s.state}</span>
                <span className="suggest__why">{s.reasons.slice(0, 2).join(" · ") || s.tags.join(", ")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
