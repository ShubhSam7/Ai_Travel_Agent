import type { CostBand, RouteOption, TripPlan } from "@/shared/api/types";

/** Which option the user picked for each leg (leg index → option index). Missing = the plan's first option. */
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

/** The option used for a leg: the user's pick if it still exists, else the first (the planner's Cheapest). */
export function chosenOption(options: RouteOption[], pick: number | undefined): RouteOption | undefined {
  return options[pick !== undefined && pick >= 0 && pick < options.length ? pick : 0];
}

/**
 * Group costs by category. Transit follows the options picked per leg, so switching a leg from train
 * to flight changes the total; stays, food and local travel come from the plan as computed.
 */
export function breakdown(plan: TripPlan, choice: LegChoice = {}): Breakdown {
  const transit = plan.legs.reduce(
    (acc, leg, i) => {
      const c = band(chosenOption(leg.options, choice[i])?.group_cost);
      return { low_inr: acc.low_inr + c.low_inr, high_inr: acc.high_inr + c.high_inr };
    },
    { ...ZERO },
  );
  const cb = plan.cost_breakdown ?? {};
  const parts: [CategoryKey, string, CostBand][] = [
    ["transit", "Transit", transit],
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
