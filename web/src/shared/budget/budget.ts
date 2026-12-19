import type { CostBand, TravelLeg, TripPlan } from "@/shared/api/types";

/** Which option the user picked for each leg (leg index → option index). Missing = the route the plan uses. */
export type LegChoice = Record<number, number>;

export type CategoryKey = "transit" | "stays" | "food" | "local";

export interface Category {
  key: CategoryKey;
  label: string;
  low: number;
  high: number;
}

export interface Breakdown {
  categories: Category[];
  low: number;
  high: number;
  mid: number;
}

const ZERO: CostBand = { low_inr: 0, high_inr: 0 };
const band = (c?: CostBand | null): CostBand => c ?? ZERO;

/** Index of the option used for a leg: the user's pick if it still exists, else the plan's own, else the first. */
export function chosenIndex(leg: Pick<TravelLeg, "options" | "chosen">, pick?: number): number {
  const ok = (i: number | undefined): i is number => i !== undefined && i >= 0 && i < leg.options.length;
  return ok(pick) ? pick : ok(leg.chosen) ? leg.chosen : 0;
}

/** True when the traveller is trying routes other than the plan's. */
export const isChanged = (legs: TravelLeg[], choice: LegChoice) =>
  legs.some((leg, i) => chosenIndex(leg, choice[i]) !== chosenIndex(leg));

/**
 * Group costs by category. Transit follows the options picked per leg, so switching a leg from train
 * to flight changes the total; stays, food and local travel come from the plan as computed.
 */
export function breakdown(plan: Pick<TripPlan, "legs" | "cost_breakdown">, choice: LegChoice = {}): Breakdown {
  const transit = plan.legs.reduce(
    (acc, leg, i) => {
      const c = band(leg.options[chosenIndex(leg, choice[i])]?.group_cost);
      return { low_inr: acc.low_inr + c.low_inr, high_inr: acc.high_inr + c.high_inr };
    },
    { ...ZERO },
  );
  const cb = plan.cost_breakdown ?? {};
  // Plans from before per-group route costs: keep the plan's own transport estimate.
  const priced = plan.legs.some((l) => l.options.some((o) => o.group_cost));
  const parts: [CategoryKey, string, CostBand][] = [
    ["transit", "Transit", priced ? transit : band(cb["Transport"])],
    ["stays", "Stays", band(cb["Stay"])],
    ["food", "Food", band(cb["Food"])],
    ["local", "Activities & local travel", band(cb["Local travel & tickets"])],
  ];
  const categories = parts.map(([key, label, c]) => ({ key, label, low: c.low_inr, high: c.high_inr }));
  const low = categories.reduce((n, c) => n + c.low, 0);
  const high = categories.reduce((n, c) => n + c.high, 0);
  return { categories, low, high, mid: Math.round((low + high) / 2) };
}

/** Divide a group amount per person (rounded to the rupee). */
export const perPerson = (inr: number, travelers: number) => Math.round(inr / Math.max(travelers, 1));

export type BudgetState = "none" | "under" | "close" | "over";

/** How the typical (mid) cost sits against the target: within 90% is "under", up to 100% "close". */
export function budgetStatus(mid: number, budget: number | null | undefined) {
  if (!budget) return { state: "none" as BudgetState, pct: null, left: null };
  const pct = Math.round((mid / budget) * 100);
  const state: BudgetState = pct > 100 ? "over" : pct >= 90 ? "close" : "under";
  return { state, pct, left: budget - mid };
}
