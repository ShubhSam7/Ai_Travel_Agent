"use client";

import { useState } from "react";

import type { TravelLeg, TripPlan } from "@/shared/api/types";
import { BudgetSummary, LegPicker, useLegChoice } from "@/shared/budget/BudgetPanel";

/** The plan page's Budget section: total or per person, recalculated as routes are tried. */
export function PlanBudget({ slug, plan, legs }: { slug: string; plan: TripPlan; legs: TravelLeg[] }) {
  const { choice, pick, reset } = useLegChoice(slug);
  const [perHead, setPerHead] = useState(false);
  return (
    <div className="plan-budget">
      <BudgetSummary plan={{ ...plan, legs }} choice={choice} perHead={perHead} onPerHead={setPerHead} />
      <h3>Transit by leg</h3>
      <LegPicker legs={legs} travelers={plan.request.travelers} choice={choice} perHead={perHead} onPick={pick} onReset={reset} />
    </div>
  );
}
