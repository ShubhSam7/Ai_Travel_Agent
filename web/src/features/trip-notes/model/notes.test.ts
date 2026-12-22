import { describe, expect, it } from "vitest";

import type { TripPlan } from "@/shared/api/types";
import { labels, notebook, scribble, sketch } from "./notes";

const cost = { low_inr: 100, high_inr: 200 };
const leg = (mode: "train" | "cab", a: string, b: string) => ({ mode, from_place: a, to_place: b, cost });
const plan = {
  request: { origin: "Lalitpur", travelers: 3, interests: [], pace: "moderate" },
  destination: "Sangla", outbound: [], inbound: [], activities: [], stays: [], insights: [], warnings: [],
  cost_breakdown: {}, group_trips: [],
  stops: [{ name: "Sangla, Himachal Pradesh", lat: 31.4, lon: 78.2, nights: 3, activities: [{ name: "Kamru Fort", category: "fort", season_ok: true }],
            stays: [], insights: [], web_finds: [], booking_links: {} }],
  legs: [
    { from_name: "Lalitpur, Uttar Pradesh", to_name: "Sangla, Himachal Pradesh", options: [{ label: "Via New Delhi", legs: [leg("train", "Lalitpur", "Delhi"), leg("cab", "Delhi", "Sangla")] }], chosen: 0 },
    { from_name: "Sangla, Himachal Pradesh", to_name: "Lalitpur, Uttar Pradesh", options: [{ label: "Bus", legs: [leg("cab", "Sangla", "Lalitpur")] }], chosen: 0 },
  ],
  days: [
    { day: 1, title: "Travel to Sangla", items: ["Train: Lalitpur → Delhi", "Check in"], est_cost_inr: 900 },
    { day: 2, title: "Sangla", items: ["Morning walk to Kamru Fort"], est_cost_inr: 500 },
    { day: 3, title: "Sangla", items: ["Rest"], est_cost_inr: 300 },
    { day: 4, title: "Head home", items: [], est_cost_inr: 900 },
  ],
  ai: { overview: "", day_notes: [{ day: 2, note: "Go early." }], top_tips: [], watch_outs: [], savings: [] },
} as unknown as TripPlan;

describe("notebook", () => {
  const pages = notebook(plan);
  it("puts each day's rides on that day, and keeps ride lines out of the to-do list", () => {
    expect(pages[0].title).toBe("Lalitpur to Sangla");
    expect(pages[0].rides.map((r) => r.mode)).toEqual(["train", "cab"]);
    expect(pages[0].items).toEqual(["Check in"]);
    expect(pages[3].rides.map((r) => r.mode)).toEqual(["cab"]);
  });
  it("shows a sight from the day's plan, and never the same photo two days running", () => {
    expect(pages.map((p) => p.photo)).toEqual(["Sangla, Himachal Pradesh", "Kamru Fort, Himachal Pradesh", "Sangla, Himachal Pradesh", null]);
    expect(pages[1].note).toBe("Go early.");
  });
});

describe("route sketch", () => {
  it("fits every place inside the box, north at the top", () => {
    const pts = sketch([{ name: "Lalitpur, UP", lat: 24.7, lon: 78.4 }, { name: "Delhi", lat: 28.6, lon: 77.2 }, { name: "Sangla, HP", lat: 31.4, lon: 78.2 }], 300, 200);
    for (const p of pts) expect(p.x >= 0 && p.x <= 300 && p.y >= 0 && p.y <= 200).toBe(true);
    expect(pts[2].y).toBeLessThan(pts[0].y);
    expect(scribble(pts)).toMatch(/^M\d+ \d+ Q/);
  });
});

describe("route labels", () => {
  it("joins places drawn on top of each other into one label", () => {
    const out = labels([{ name: "Lalitpur", x: 10, y: 200 }, { name: "Sangla", x: 100, y: 20 }, { name: "Chitkul", x: 110, y: 18 }, { name: "Kalpa", x: 96, y: 30 }]);
    expect(out.map((o) => o.name)).toEqual(["Lalitpur", "Sangla · Chitkul · Kalpa"]);
  });
});
