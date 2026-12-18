"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import type { PlanRecord, RouteOption } from "@/shared/api/types";
import { duration, inr } from "@/shared/lib/format";
import { listTrips, type SavedTrip } from "@/shared/lib/myTrips";
import { Icon } from "@/shared/ui/Icon";
import { fetchPlanRecord } from "../api/budgetApi";
import { breakdown, budgetStatus, chosenOption, perPerson, type CategoryKey, type LegChoice } from "../model/budget";

const COLOR: Record<CategoryKey, string> = { transit: "#C85A32", stays: "#4A7FB5", food: "#2E6F5E", local: "#A8957B" };
const MODE: Record<string, string> = { train: "🚆", flight: "✈️", bus: "🚌", cab: "🚕", ferry: "⛴️", walk: "🚶" };
const choiceKey = (slug: string) => `tripplanner:budget:${slug}`;

function readChoice(slug: string): LegChoice {
  try {
    return JSON.parse(localStorage.getItem(choiceKey(slug)) || "{}") as LegChoice;
  } catch {
    return {};
  }
}

const minutes = (o: RouteOption) => o.legs.reduce((n, l) => n + (l.duration_min ?? 0), 0);

/** The active trip's costs by category against its target budget; transit follows the picked route per leg. */
export function BudgetView() {
  const [trips, setTrips] = useState<SavedTrip[]>([]);
  const [slug, setSlug] = useState<string | null>(null);
  const [record, setRecord] = useState<PlanRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [choice, setChoice] = useState<LegChoice>({});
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
    setChoice(readChoice(slug));
    fetchPlanRecord(slug).then(setRecord).catch((e) => setError((e as Error).message));
  }, [slug]);

  function pick(leg: number, option: number) {
    if (!slug) return;
    const next = { ...choice, [leg]: option };
    setChoice(next);
    try {
      localStorage.setItem(choiceKey(slug), JSON.stringify(next));
    } catch {
      /* not remembered, still applied */
    }
  }

  const plan = record?.plan ?? null;
  const b = useMemo(() => (plan ? breakdown(plan, choice) : null), [plan, choice]);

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

  const travelers = plan?.request.travelers ?? 1;
  const target = plan?.request.budget_inr ?? null;
  const show = (inrAmount: number) => inr(perHead ? perPerson(inrAmount, travelers) : inrAmount);
  const status = b ? budgetStatus(b.mid, target) : null;
  const scale = b ? Math.max(b.mid, target ?? 0, 1) : 1;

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
      {!error && !b && <div className="card"><p className="muted">Loading the trip…</p></div>}
      {record && !plan && !error && (
        <div className="card"><p className="muted">This trip is still being planned or didn&apos;t finish. Open it to check.</p></div>
      )}

      {plan && b && status && (
        <>
          <section className="card budget-sum" aria-label="Budget summary">
            <div className="budget-sum__top">
              <div>
                <span className="label">Estimated total{perHead ? " per person" : ` for ${travelers}`}</span>
                <strong className="budget-sum__total num">{show(b.mid)}</strong>
                <span className="faint small num">range {show(b.low)} – {show(b.high)}</span>
              </div>
              <div className="budget-sum__side">
                <div className="segmented segmented--2" role="radiogroup" aria-label="Show amounts">
                  <button type="button" role="radio" aria-checked={!perHead} className={!perHead ? "on" : ""} onClick={() => setPerHead(false)}>Group</button>
                  <button type="button" role="radio" aria-checked={perHead} className={perHead ? "on" : ""} onClick={() => setPerHead(true)}>Per person</button>
                </div>
                {status.state === "none" ? (
                  <span className="pill pill--muted">No budget set</span>
                ) : (
                  <span className={`pill ${status.state === "over" ? "pill--bad" : status.state === "close" ? "pill--warn" : "pill--good"}`}>
                    {status.pct}% of {show(target!)} · {status.left! >= 0 ? `${show(status.left!)} left` : `${show(-status.left!)} over`}
                  </span>
                )}
              </div>
            </div>

            <div className="alloc" role="img"
                 aria-label={b.categories.map((c) => `${c.label} ${Math.round(((c.low + c.high) / 2 / b.mid) * 100)}%`).join(", ")}>
              {b.categories.map((c) => (
                <span key={c.key} style={{ width: `${(((c.low + c.high) / 2) / scale) * 100}%`, background: COLOR[c.key] }} />
              ))}
              {target && <i className="alloc__target" style={{ left: `${Math.min((target / scale) * 100, 100)}%` }} title={`Budget ${inr(target)}`} />}
            </div>

            <ul className="cats">
              {b.categories.map((c) => {
                const mid = (c.low + c.high) / 2;
                return (
                  <li key={c.key}>
                    <span className="cats__dot" style={{ background: COLOR[c.key] }} />
                    <span className="cats__label">{c.label}</span>
                    <span className="faint small num">{b.mid ? Math.round((mid / b.mid) * 100) : 0}%</span>
                    <span className="num cats__val">{show(c.low)} – {show(c.high)}</span>
                  </li>
                );
              })}
            </ul>
          </section>

          <section className="card" aria-labelledby="transit-title">
            <div className="card__head"><h2 id="transit-title">Transit by leg</h2></div>
            <ol className="legpick">
              {plan.legs.map((leg, i) => {
                const chosen = chosenOption(leg.options, choice[i]);
                return (
                  <li key={i}>
                    <p className="legpick__route">{leg.from_name.split(",")[0]} → {leg.to_name.split(",")[0]}</p>
                    {leg.options.length === 0 ? (
                      <p className="faint small">No route found for this leg.</p>
                    ) : (
                      <div className="legpick__opts" role="radiogroup" aria-label={`Route for ${leg.from_name} to ${leg.to_name}`}>
                        {leg.options.map((o, j) => (
                          <button key={j} type="button" role="radio" aria-checked={o === chosen}
                                  className={`legopt${o === chosen ? " legopt--on" : ""}`} onClick={() => pick(i, j)}>
                            <span className="legopt__label">{o.label}</span>
                            <span aria-hidden>{o.legs.map((l) => MODE[l.mode] ?? "•").join(" ")}</span>
                            <span className="faint small">{duration(minutes(o))}</span>
                            <strong className="num">{o.group_cost ? show(Math.round((o.group_cost.low_inr + o.group_cost.high_inr) / 2)) : "—"}</strong>
                          </button>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
            <p className="faint small">
              Stays use the stay picked for each stop; food and local travel scale with days and travellers. All figures are estimates.{" "}
              <Link href={`/p/${slug}`}>Open the trip</Link>
            </p>
          </section>
        </>
      )}
    </div>
  );
}
