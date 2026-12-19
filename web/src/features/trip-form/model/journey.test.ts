import { describe, expect, it } from "vitest";

import { applyReading, EMPTY_JOURNEY, problem, stopsOf, toJourneyRequest, tripLength, type Journey } from "./journey";

const typed: Journey = { ...EMPTY_JOURNEY, words: "Delhi se 4 log, 5 din, 40k mein Himachal: Jibhi, Shoja" };
const draft = { origin: "Delhi", stops: [{ place: "Jibhi, Himachal Pradesh", nights: 2 }, { place: "Shoja, Himachal Pradesh" }], start_date: "2027-03-10", days: 5, travelers: 4, budget_inr: 40000, interests: ["nature"] };

describe("the guided journey", () => {
  it("fills in what was said, and keeps what the traveller set", () => {
    expect(applyReading(typed, draft, typed.words)).toMatchObject({ origin: "Delhi", from: "2027-03-10", to: "2027-03-14", adults: 4, budget: "40000" });
    const mine = applyReading({ ...typed, origin: "Agra", from: "2027-04-01", to: "2027-04-03", adults: 1, kids: 2, budget: "9000" }, draft, typed.words);
    expect(mine).toMatchObject({ origin: "Agra", from: "2027-04-01", to: "2027-04-03", adults: 1, kids: 2, budget: "9000" });
  });
  it("becomes a trip request with every wish in it", () => {
    const j = { ...applyReading(typed, draft, typed.words), kids: 1, style: "Comfort" as const, wishes: "quiet stays", dropped: ["Shoja, Himachal Pradesh"] };
    const r = toJourneyRequest(j);
    expect(stopsOf(j)).toHaveLength(1);
    expect(r).toMatchObject({ origin: "Delhi", days: 5, travelers: 5, budget_inr: 40000, stops: [{ place: "Jibhi, Himachal Pradesh", nights: 2 }], interests: ["nature"] });
    expect(r.description).toMatch(/Himachal.*quiet stays.*1 child\..*Comfort/s);
  });
  it("says what is missing", () => {
    expect(problem(EMPTY_JOURNEY)).toMatch(/where/);
    expect(problem({ ...typed, origin: "Delhi" })).toMatch(/first and last/);
    expect(problem({ ...typed, origin: "Delhi", from: "2027-01-01", to: "2027-03-01" })).toMatch(/30 days/);
    expect(problem({ ...typed, origin: "Delhi", from: "2027-01-01", to: "2027-01-01" })).toBeNull();
    expect(tripLength({ from: "2027-02-27", to: "2027-03-02" })).toBe(4);
  });
});
