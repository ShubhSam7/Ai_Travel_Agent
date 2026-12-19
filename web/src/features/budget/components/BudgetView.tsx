"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import type { PlanRecord } from "@/shared/api/types";
import { BudgetSummary, LegPicker, useLegChoice } from "@/shared/budget/BudgetPanel";
import { listTrips, type SavedTrip } from "@/shared/lib/myTrips";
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

  return (
    <div className="a-root a-wrap a-page" style={{ maxWidth: 860 }}>
      <header><h1>Budget</h1><p>{slug === "" ? "Plan a trip first, and its costs will show here." : "What this journey is likely to cost. Try another route for any leg and the totals follow."}</p></header>
      {slug === "" && <Link href="/" className="a-btn pri">Plan a trip</Link>}
      {trips.length > 0 && (
        <label className="a-field" style={{ marginBottom: 20 }}>Trip
          <select value={slug ?? ""} onChange={(e) => setSlug(e.target.value)}>
            {trips.map((t) => <option key={t.slug} value={t.slug}>{t.title}</option>)}
            {slug && !trips.some((t) => t.slug === slug) && <option value={slug}>This trip</option>}
          </select>
        </label>
      )}
      {error && <p className="a-err" role="alert">{error}</p>}
      {slug && !error && !record && <p className="a-mut" role="status"><span className="a-spin" />Loading the trip…</p>}
      {record && !plan && !error && <p className="a-mut">This trip is still being planned, or didn’t finish. <Link href={`/p/${slug}`}>Open it to check</Link>.</p>}
      {plan && (
        <>
          <div className="a-card" style={{ padding: "28px 30px" }}><BudgetSummary plan={plan} choice={choice} perHead={perHead} onPerHead={setPerHead} /></div>
          <section className="a-card" aria-labelledby="transit-title" style={{ padding: "24px 30px", marginTop: 18 }}>
            <h2 id="transit-title" style={{ fontSize: 24, marginBottom: 16 }}>Transport, leg by leg</h2>
            <LegPicker legs={plan.legs} travelers={plan.request.travelers} choice={choice} perHead={perHead} onPick={pick} onReset={reset} />
            <p className="a-sm" style={{ marginTop: 10 }}><Link href={`/p/${slug}`}>Open the trip</Link></p>
          </section>
        </>
      )}
    </div>
  );
}
