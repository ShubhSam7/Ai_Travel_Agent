import { describe, expect, it } from "vitest";

import type { PlanRecord } from "@/shared/api/types";
import { routeText, shareSummary } from "./shareSummary";

const record = (extra: object = {}) => ({
  slug: "abc123", status: "done", events: [], extras: null,
  request: { origin: "Lalitpur, Uttar Pradesh", stops: [{ place: "Kaziranga" }, { place: "Shillong" }, { place: "Tawang" }],
             days: 10, travelers: 3, interests: [], pace: "moderate", budget_inr: 150000 },
  plan: { total_cost: { low_inr: 66570, high_inr: 146490 }, stops: [{}, {}, {}] },
  ...extra,
}) as unknown as PlanRecord;

describe("share previews", () => {
  it("summarises route, length, group and the estimated total", () => {
    const s = shareSummary(record());
    expect(s.title).toBe("Lalitpur → Kaziranga → Shillong → Tawang · 10 days · 3 travellers · ~₹1,06,530");
    expect(s.description).toMatch(/^3 stops: /);
  });

  it("uses the budget while the plan is still being made", () => {
    expect(shareSummary(record({ plan: null, status: "running" })).facts).toEqual(["10 days", "3 travellers", "budget ₹1,50,000"]);
  });

  it("says so when the trip can't be done, and gives no total", () => {
    const review = { status: "blocked", summary: "Not possible in 3 days", issues: [] };
    const s = shareSummary(record({ plan: { total_cost: { low_inr: 1, high_inr: 3 }, stops: [{}], review } }));
    expect(s.description).toBe("This trip doesn’t work yet: Not possible in 3 days.");
    expect(s.facts).toEqual(["10 days", "3 travellers", "budget ₹1,50,000"]);
  });

  it("shortens long routes and handles a missing plan", () => {
    expect(routeText("Delhi", ["A", "B", "C", "D", "Leh"])).toBe("Delhi → A → … → Leh");
    expect(shareSummary(null).title).toBe("TripPlanner · India trip plan");
  });
});
