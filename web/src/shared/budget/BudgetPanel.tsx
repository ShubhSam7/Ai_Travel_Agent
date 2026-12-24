"use client";

import { useEffect, useState } from "react";

import type { RouteOption, TravelLeg, TripPlan } from "@/shared/api/types";
import { duration, inr } from "@/shared/lib/format";
import { Icon } from "@/shared/ui/Icon";
import { breakdown, budgetStatus, chosenIndex, isChanged, perPerson, type CategoryKey, type LegChoice } from "./budget";

/* The trip's costs, shared by the Budget screen and the plan page. Routes tried here are remembered per trip in
   this browser, so both show the same numbers; the plan itself doesn't change. */

const COLOR: Record<CategoryKey, string> = { transit: "var(--accent)", stays: "var(--good)", food: "var(--flight)", local: "var(--faint)" };
const choiceKey = (slug: string) => `tripplanner:budget:${slug}`;
const minutes = (o: RouteOption) => o.duration_min ?? o.legs.reduce((n, l) => n + (l.duration_min ?? 0), 0);

export function useLegChoice(slug: string | null) {
  const [choice, setChoice] = useState<LegChoice>({});
  useEffect(() => {
    let saved: LegChoice = {};
    try {
      if (slug) saved = JSON.parse(localStorage.getItem(choiceKey(slug)) || "{}") as LegChoice;
    } catch {
      /* unreadable: start from the plan's routes */
    }
    setChoice(saved);
  }, [slug]);

  const store = (next: LegChoice) => {
    setChoice(next);
    try {
      if (slug) localStorage.setItem(choiceKey(slug), JSON.stringify(next));
    } catch {
      /* not remembered, still applied */
    }
  };
  return { choice, pick: (leg: number, option: number) => store({ ...choice, [leg]: option }), reset: () => store({}) };
}

type SummaryPlan = Pick<TripPlan, "legs" | "cost_breakdown" | "request">;

export function BudgetSummary({ plan, choice, perHead, onPerHead }: {
  plan: SummaryPlan; choice: LegChoice; perHead: boolean; onPerHead: (on: boolean) => void;
}) {
  const b = breakdown(plan, choice);
  const travelers = plan.request.travelers;
  const target = plan.request.budget_inr ?? null;
  const show = (inrAmount: number) => inr(perHead ? perPerson(inrAmount, travelers) : inrAmount);
  const status = budgetStatus(b.mid, target);
  const scale = Math.max(b.mid, target ?? 0, 1);
  return (
    <div className="budget-sum" role="group" aria-label="Budget summary">
      <div className="budget-sum__top">
        <div>
          <span className="label">Estimated total{perHead ? " per person" : ` for ${travelers}`}</span>
          <strong className="budget-sum__total num">{show(b.mid)}</strong>
          <span className="faint small num">range {show(b.low)} – {show(b.high)}</span>
        </div>
        <div className="budget-sum__side">
          <div className="segmented segmented--2" role="radiogroup" aria-label="Show amounts">
            <button type="button" role="radio" aria-checked={!perHead} className={!perHead ? "on" : ""} onClick={() => onPerHead(false)}>Total</button>
            <button type="button" role="radio" aria-checked={perHead} className={perHead ? "on" : ""} onClick={() => onPerHead(true)}>Per person</button>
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
    </div>
  );
}

export function LegPicker({ legs, travelers, choice, perHead, onPick, onReset }: {
  legs: TravelLeg[]; travelers: number; choice: LegChoice; perHead: boolean;
  onPick: (leg: number, option: number) => void; onReset: () => void;
}) {
  const show = (inrAmount: number) => inr(perHead ? perPerson(inrAmount, travelers) : inrAmount);
  return (
    <>
      <ol className="legpick">
        {legs.map((leg, i) => {
          const chosen = chosenIndex(leg, choice[i]);
          return (
            <li key={i}>
              <p className="legpick__route">{leg.from_name.split(",")[0]} → {leg.to_name.split(",")[0]}</p>
              {leg.options.length === 0 ? (
                <p className="faint small">No route found for this leg.</p>
              ) : (
                <div className="legpick__opts" role="radiogroup" aria-label={`Route for ${leg.from_name} to ${leg.to_name}`}>
                  {leg.options.map((o, j) => (
                    <button key={j} type="button" role="radio" aria-checked={j === chosen}
                            className={`legopt${j === chosen ? " legopt--on" : ""}`} onClick={() => onPick(i, j)}>
                      <span className="legopt__label">{o.label}{o.via && !o.label.startsWith("Via ") ? ` · via ${o.via}` : ""}{j === chosenIndex(leg) && leg.options.length > 1 ? " · in plan" : ""}</span>
                      <span aria-hidden style={{ display: "inline-flex", gap: 6 }}>{o.legs.filter((l) => l.mode !== "walk").map((l, k) => <Icon key={k} name={l.mode} size={17} />)}</span>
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
      {isChanged(legs, choice) && (
        <p className="small">
          You&apos;re trying other routes; the plan itself hasn&apos;t changed.{" "}
          <button type="button" className="btn btn--ghost btn--small no-print" onClick={onReset}>Back to the plan&apos;s routes</button>
        </p>
      )}
      <p className="faint small">
        Stays use the stay picked for each stop; food and local travel scale with days and travellers. All figures are estimates.
      </p>
    </>
  );
}
