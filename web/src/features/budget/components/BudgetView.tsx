"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import type { PlanRecord } from "@/shared/api/types";
import { BudgetSummary, LegPicker, useLegChoice } from "@/shared/budget/BudgetPanel";
import { listTrips, type SavedTrip } from "@/shared/lib/myTrips";
import { Icon } from "@/shared/ui/Icon";
import { fetchPlanRecord } from "../api/budgetApi";

/** The active trip's costs by category against its target budget; transit follows the picked route per leg. */
export function BudgetView() {
  const [trips, setTrips] = useState<SavedTrip[]>([]);
  const [slug, setSlug] = useState<string | null>(null);
  const [record, setRecord] = useState<PlanRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { choice, pick, reset } = useLegChoice(slug);
  const [perHead, setPerHead] = useState(false);

  // Which trip: ?trip=<slug> (from a plan page), else the most recent one in My Trips.
  useEffect(() => {
    const saved = listTrips();
    setTrips(saved);
    setSlug(new URLSearchParams(window.location.search).get("trip") ?? saved[0]?.slug ?? "");
  }, []);

  useEffect(() => {
    if (!slug) return;
    setRecord(null);
    setError(null);
    fetchPlanRecord(slug).then(setRecord).catch((e) => setError((e as Error).message));
  }, [slug]);

  const plan = record?.plan ?? null;

  if (slug === "") {
    return (
      <div className="budget-page">
        <header className="planner__intro"><h1>Budget</h1></header>
        <div className="card trips__empty">
          <p className="muted">Plan a trip first; its costs will show here.</p>
          <Link href="/" className="btn btn--primary">Plan a trip <Icon name="arrow" size={16} /></Link>
        </div>
      </div>
    );
  }

  return (
    <div className="budget-page">
      <header className="budget-page__head">
        <div className="planner__intro">
          <h1>Budget</h1>
          <p className="muted">Estimated costs for the trip, by category. Pick a different route for any leg and the totals update.</p>
        </div>
        {trips.length > 0 && (
          <label className="field budget-page__trip">
            <span className="label">Trip</span>
            <select value={slug ?? ""} onChange={(e) => setSlug(e.target.value)}>
              {trips.map((t) => <option key={t.slug} value={t.slug}>{t.title}</option>)}
              {slug && !trips.some((t) => t.slug === slug) && <option value={slug}>This trip</option>}
            </select>
          </label>
        )}
      </header>

      {error && <p className="form__error">{error}</p>}
      {!error && !record && <div className="card"><p className="muted">Loading the trip…</p></div>}
      {record && !plan && !error && (
        <div className="card"><p className="muted">This trip is still being planned or didn&apos;t finish. Open it to check.</p></div>
      )}

      {plan && (
        <>
          <section className="card"><BudgetSummary plan={plan} choice={choice} perHead={perHead} onPerHead={setPerHead} /></section>
          <section className="card" aria-labelledby="transit-title">
            <div className="card__head"><h2 id="transit-title">Transit by leg</h2></div>
            <LegPicker legs={plan.legs} travelers={plan.request.travelers} choice={choice} perHead={perHead} onPick={pick} onReset={reset} />
            <p className="faint small"><Link href={`/p/${slug}`}>Open the trip</Link></p>
          </section>
        </>
      )}
    </div>
  );
}
