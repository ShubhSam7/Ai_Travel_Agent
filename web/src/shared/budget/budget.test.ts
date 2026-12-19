import { describe, expect, it } from "vitest";

import type { RouteOption, TripPlan } from "@/shared/api/types";
import { breakdown, budgetStatus, chosenIndex, isChanged, perPerson } from "./budget";

const opt = (label: string, low: number, high: number): RouteOption => ({ label, legs: [], group_cost: { low_inr: low, high_inr: high } });

const plan = {
  legs: [
    { from_name: "Lalitpur", to_name: "Kaziranga", options: [opt("Cheapest", 3400, 4500), opt("Fastest", 22000, 44000)] },
    { from_name: "Kaziranga", to_name: "Lalitpur", options: [opt("Cheapest", 3000, 4000)] },
  ],
  cost_breakdown: {
    Transport: { low_inr: 6400, high_inr: 8500 },
    Stay: { low_inr: 10000, high_inr: 20000 },
    Food: { low_inr: 6000, high_inr: 12000 },
    "Local travel & tickets": { low_inr: 2000, high_inr: 4000 },
  },
} as unknown as TripPlan;

describe("breakdown", () => {
  it("uses the plan's first option per leg by default", () => {
    const b = breakdown(plan);
    expect(b.categories.map((c) => [c.key, c.low, c.high])).toEqual([
      ["transit", 6400, 8500], ["stays", 10000, 20000], ["food", 6000, 12000], ["local", 2000, 4000],
    ]);
    expect([b.low, b.high, b.mid]).toEqual([24400, 44500, 34450]);
  });

  it("recalculates transit when a leg is switched to another option (train → flight)", () => {
    const b = breakdown(plan, { 0: 1 });
    expect(b.categories[0]).toMatchObject({ low: 25000, high: 48000 });
    expect(b.low).toBe(24400 - 3400 + 22000);
  });

  it("ignores a pick that no longer exists and missing categories", () => {
    expect(chosenIndex(plan.legs[1], 5)).toBe(0);
    const bare = breakdown({ legs: [], cost_breakdown: {} } as unknown as TripPlan);
    expect([bare.low, bare.high]).toEqual([0, 0]);
  });
});

describe("the route the plan uses", () => {
  const flies = { ...plan, legs: [{ ...plan.legs[0], chosen: 1 }, plan.legs[1]] } as TripPlan; // "fly there"

  it("is the default, not the cheapest one", () => {
    expect(breakdown(flies).categories[0]).toMatchObject({ low: 25000, high: 48000 });
  });

  it("gives way to a route being tried, and knows the difference", () => {
    expect(breakdown(flies, { 0: 0 }).categories[0]).toMatchObject({ low: 6400, high: 8500 });
    expect(isChanged(flies.legs, {})).toBe(false);
    expect(isChanged(flies.legs, { 0: 1 })).toBe(false);
    expect(isChanged(flies.legs, { 0: 0 })).toBe(true);
  });

  it("falls back to the saved transport cost on old plans without group prices", () => {
    expect(breakdown({ ...plan, legs: [] }).categories[0]).toMatchObject({ low: 6400, high: 8500 });
  });
});

describe("per person and status", () => {
  it("splits per traveller", () => {
    expect(perPerson(34450, 3)).toBe(11483);
    expect(perPerson(1000, 0)).toBe(1000);
  });

  it("reads the typical cost against the target", () => {
    expect(budgetStatus(34450, null).state).toBe("none");
    expect(budgetStatus(30000, 40000)).toEqual({ state: "under", pct: 75, left: 10000 });
    expect(budgetStatus(37000, 40000).state).toBe("close");
    expect(budgetStatus(45000, 40000)).toMatchObject({ state: "over", left: -5000 });
  });
});
