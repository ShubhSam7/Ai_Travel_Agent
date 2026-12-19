"use client";

import { useState } from "react";

import type { TravelLeg, TripPlan } from "@/shared/api/types";
import { BudgetSummary, LegPicker, useLegChoice } from "@/shared/budget/BudgetPanel";

/** The itinerary's costs: total or per person, recalculated as routes are tried. */
export function PlanBudget({ slug, plan, legs }: { slug: string; plan: TripPlan; legs: TravelLeg[] }) {
  const { choice, pick, reset } = useLegChoice(slug);
  const [perHead, setPerHead] = useState(false);
  return (
    <div className="plan-budget">
      <BudgetSummary plan={{ ...plan, legs }} choice={choice} perHead={perHead} onPerHead={setPerHead} />
      <details className="no-print" style={{ marginTop: 16 }}>
        <summary>Try other routes</summary>
        <LegPicker legs={legs} travelers={plan.request.travelers} choice={choice} perHead={perHead} onPick={pick} onReset={reset} />
      </details>
      <p className="a-sm a-fnt" style={{ marginTop: 12 }}>All figures are estimates. Check live prices before booking.</p>
    </div>
  );
}
