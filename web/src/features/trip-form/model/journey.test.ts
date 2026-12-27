import { describe, expect, it } from "vitest";

import { answerPlace, applyReading, EMPTY_JOURNEY, problem, stopsOf, toJourneyRequest, tripLength, understood, type Journey } from "./journey";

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
  const ne = { region: { name: "North East", states: ["Assam", "Meghalaya"] }, named_places: [], days_min: 8, days_max: 10, people: 4, who: "3 friends", must_haves: ["waterfalls"], avoid: ["crowds"], said: {}, open: true };
  it("shows what it understood, and a removed limit stays removed", () => {
    let j = applyReading({ ...EMPTY_JOURNEY, words: "north east" }, { start_date: "2027-01-01", days: 10, travelers: 4 }, "north east", ne);
    expect(understood(j).map((u) => u.text)).toEqual(["North East", "8–10 days", "4 people", "waterfalls", "Avoid crowds", expect.stringMatching(/^Starting /)]);
    expect(toJourneyRequest({ ...j, origin: "Lalitpur" }).brief).toMatchObject({ region: { name: "North East" }, days_min: 8, days_max: 10, people: 4, open: true });
    j = understood(j)[0].without(j);
    expect(toJourneyRequest(j).brief?.region).toBeNull();
  });
  it("shows the month, start city and budget they named, over the city it remembered", () => {
    const words = "4 days in Spiti from Delhi in January on ₹20,000", brief = { ...ne, region: null, days_min: 4, days_max: 4, people: null, must_haves: [], avoid: [], month: 1 };
    const d = { origin: "Delhi", stops: [{ place: "Spiti, Himachal Pradesh" }], start_date: "2027-01-01", days: 4, budget_inr: 20000 };
    const j = applyReading({ ...EMPTY_JOURNEY, words, origin: "Pune" }, d, words, brief, [], "Pune");
    expect(understood(j).map((u) => u.text)).toEqual(["Spiti", "4 days", "In January", "From Delhi", "Budget ₹20,000"]); // not "Starting 1 Jan", a day nobody named
    expect(understood(j).find((u) => u.key === "month")!.without(j)).toMatchObject({ from: "", brief: { month: null } });
    expect(toJourneyRequest(j).brief?.month).toBeNull(); // the dates picked are the last word
    expect(applyReading({ ...j, words: "from Agra" }, { ...d, origin: "Agra", budget_inr: 9000 }, "from Agra", brief)).toMatchObject({ origin: "Agra", budget: "9000" });
  });
  it("asks only which place was meant, and uses the answer", () => {
    const q = { field: "place", text: "Which Udaipur?", options: ["Udaipur, Rajasthan", "Udaipur, Tripura"] };
    const j = applyReading(typed, { stops: [{ place: "Udaipur" }] }, typed.words, null, [q, { field: "pace", text: "Pace?", options: ["slow"] }]);
    expect(j.asks).toEqual([q]);
    expect(answerPlace(j, q, "Udaipur, Rajasthan")).toMatchObject({ asks: [], draft: { stops: [{ place: "Udaipur, Rajasthan" }] } });
  });
});
