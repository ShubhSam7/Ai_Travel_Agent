import { describe, expect, it } from "vitest";

import type { Leg, TripPlan } from "@/shared/api/types";
import { lead, suggestions, tripNodes, type AtlasData } from "./nodes";
import { levels, sheet, soften } from "./layers";
import { clusters, frame, heightAt, kmBetween, rivers, snowline } from "./terrain";

const leg = (mode: Leg["mode"], a: string, b: string): Leg => ({ mode, from_place: a, to_place: b, cost: { low_inr: 1, high_inr: 1 } });
const stop = (name: string, lon: number, lat: number) => ({ name, lon, lat, nights: 2, activities: [], stays: [], insights: [], web_finds: [], booking_links: {} });
const plan = {
  request: { origin: "Lalitpur" }, stops: [stop("Jibhi, Himachal Pradesh", 77.36, 31.59), stop("Shoja, Himachal Pradesh", 77.37, 31.56)],
  days: ["Travel to Jibhi", "Lake", "Travel to Shoja", "Forest", "Head home"].map((title, i) => ({ day: i + 1, title, items: [], est_cost_inr: 0 })),
  legs: [
    { from_name: "Lalitpur, Uttar Pradesh", to_name: "Jibhi", options: [{ label: "Cheapest", legs: [] }, { label: "Fastest", legs: [leg("train", "Lalitpur (LAR)", "Sirhind Jn (SIR)"), leg("bus", "Sirhind Jn", "Jibhi")] }], chosen: 1 },
    { from_name: "Jibhi", to_name: "Shoja", options: [{ label: "Cheapest", legs: [leg("cab", "Jibhi", "Shoja")] }] },
    { from_name: "Shoja", to_name: "Lalitpur", options: [{ label: "Cheapest", legs: [leg("cab", "Shoja", "Jibhi Halt"), leg("flight", "X (A)", "Y (B)")] }] },
  ],
} as unknown as TripPlan;
const L: [number, number] = [78.42, 24.69];
const data: AtlasData = { origin: L, complete: true, segments: [
  { leg: 0, i: 0, mode: "train", from: "Lalitpur", to: "Sirhind", a: L, b: [76.39, 30.63] },
  { leg: 0, i: 1, mode: "bus", from: "Sirhind", to: "Jibhi", a: [76.39, 30.63], b: [77.36, 31.59] },
  { leg: 1, i: 0, mode: "cab", from: "Jibhi", to: "Shoja", a: [77.36, 31.59], b: [77.37, 31.56] },
  { leg: 2, i: 0, mode: "cab", from: "Shoja", to: "Jibhi Halt", a: [77.37, 31.56], b: [77.4, 31.6] },
  { leg: 2, i: 1, mode: "flight", from: "Jibhi Halt", to: "Lalitpur", a: [77.4, 31.6], b: L },
] };

describe("the trip as a timeline", () => {
  const nodes = tripNodes(plan, data);
  it("lists the start, real changes of transport, every stop and home", () => {
    expect(nodes.map((n) => `${n.no} ${n.kind} ${n.name}`)).toEqual([
      " overview Overview", "01 origin Lalitpur", "02 gateway Sirhind", "03 stop Jibhi", "04 stop Shoja", "05 home Lalitpur"]); // the halt next to Shoja is not a place of its own
  });
  it("uses the route in the plan, and gives each stop its days", () => {
    expect([nodes[2].inn?.mode, nodes[2].out?.mode]).toEqual(["train", "bus"]);
    expect(nodes[3].days.map((d) => d.day)).toEqual([1, 2]);
    expect(nodes[4].days.map((d) => d.day)).toEqual([3, 4]);
    expect(nodes[3].order).toEqual([1, 2]);
  });
  it("shows a stop from the day they get there, not the day they set off", () => {
    const day = (i: number) => `2027-01-${String(8 + i).padStart(2, "0")}`;
    const dated = { ...plan, days: plan.days.map((d, i) => ({ ...d, date: day(i) })), stops: plan.stops.map((s, i) => ({ ...s, arrive: day(i ? 2 : 1) })) };
    const late = tripNodes(dated, data);
    expect(late.map((n) => n.days[0]?.date)).toEqual([undefined, day(0), undefined, day(1), day(2), day(4)]); // the change in Sirhind: that night or the next morning, so no date
    expect(late[3].days.map((d) => d.day)).toEqual([2]);
    expect(late[4].days.map((d) => d.day)).toEqual([3, 4]);
  });
  it("cuts a note at a sentence, not at a decimal point", () => {
    expect(lead("Walk to the lake (7.5 km). Pack lunch. Then rest.", 40)).toBe("Walk to the lake (7.5 km). Pack lunch.");
    expect(lead("A winter loop. This one goes on for far too long to fit. Short end.", 30)).toBe("A winter loop.");
  });
  it("suggests changes that make sense for this trip", () => {
    expect(suggestions(plan)).toContain("Take the train on the way home");
    expect(suggestions(plan).some((s) => s.startsWith("Drop"))).toBe(false); // only two stops
  });
  it("suggests what would make the trip fit first", () => {
    const ideas = [{ kind: "shorter", text: "Make it 4 days: about ₹2,000 less.", ask: "Make it 4 days" }, { kind: "cheaper", text: "Stay at X" }];
    expect(suggestions({ ...plan, ideas })).toEqual(["Make it 4 days"]);
  });
  it("suggests the length a blocked trip needs", () => {
    const review = { status: "blocked", issues: [], summary: "Not possible in 3 days: the whole trip needs at least 4 days" };
    expect(suggestions({ ...plan, review })).toEqual(["Make it 4 days", "Suggest a closer place"]);
  });
});

describe("terrain", () => {
  it("frames a route with room around it, never a sliver", () => {
    const b = frame([[77, 10], [77, 30]], 0.1, 1);
    const k = Math.cos((20 * Math.PI) / 180);
    expect(((b.e - b.w) * k) / (b.n - b.s)).toBeCloseTo(1 / 1.7, 2);
    expect(b.n).toBeGreaterThan(31);
  });
  it("groups stops that share a valley", () => {
    const g = clusters([{ at: [77.36, 31.59] }, { at: [72.87, 19.07] }, { at: [77.43, 31.64] }] as { at: [number, number] }[], 35);
    expect(g.map((x) => x.length).sort()).toEqual([1, 2]);
    expect(Math.round(kmBetween([72.87, 19.07], [73.85, 18.52]))).toBe(120);
  });
  it("runs rivers along the valley floor, and not in the sea", () => {
    const nx = 41, ny = 41, h = Array.from({ length: nx * ny }, (_, c) => Math.abs((c % nx) - 20) * 10 + (ny - Math.floor(c / nx)));
    const r = rivers(h, nx, ny);
    expect(r[30 * nx + 20]).toBeGreaterThan(0.3);
    expect(r[30 * nx + 5]).toBeLessThan(0.1);
    expect(Math.max(...rivers(h.map(() => -5), nx, ny))).toBe(0);
  });
  it("reads heights between grid points, and knows where snow falls", () => {
    const g = { b: { w: 0, e: 1, s: 0, n: 1 }, nx: 2, ny: 2, h: new Float32Array([0, 100, 0, 100]), river: new Float32Array(4), lo: 0, hi: 100 };
    expect(heightAt(g, [0.5, 0.5])).toBeCloseTo(50, 0);
    expect(snowline(31, 1)).toBeLessThan(snowline(31, 7));
    expect(snowline(18, 1)).toBeGreaterThan(9000);
  });
});

describe("layers", () => {
  const n = 41, hill = Float32Array.from({ length: n * n }, (_, c) => 1000 - 50 * Math.hypot((c % n) - 20, Math.floor(c / n) - 20));
  const area = (t: number[]) => { let a = 0; for (let q = 0; q < t.length; q += 6) a += Math.abs((t[q + 2] - t[q]) * (t[q + 5] - t[q + 1]) - (t[q + 4] - t[q]) * (t[q + 3] - t[q + 1])) / 2; return a; };
  it("cuts a round hill into round sheets, each with one closed rim", () => {
    const { top, rim } = sheet(hill, n, n, 500); // radius 10
    expect(Math.abs(area(top) - Math.PI * 100)).toBeLessThan(5);
    let len = 0; const ends = new Map<string, number>(), key = (x: number, z: number) => `${x.toFixed(6)},${z.toFixed(6)}`;
    for (let q = 0; q < rim.length; q += 4) { len += Math.hypot(rim[q + 2] - rim[q], rim[q + 3] - rim[q + 1]); for (const p of [key(rim[q], rim[q + 1]), key(rim[q + 2], rim[q + 3])]) ends.set(p, (ends.get(p) ?? 0) + 1); }
    expect(Math.abs(len - 2 * Math.PI * 10)).toBeLessThan(2);
    expect([...ends.values()].every((v) => v % 2 === 0)).toBe(true);
    expect(area(sheet(hill, n, n, 800).top)).toBeLessThan(area(top));
  });
  it("closes a sheet that runs off the map", () => {
    const flat = new Float32Array(100).fill(50), { top, rim } = sheet(flat, 10, 10, 10);
    expect(area(top)).toBeCloseTo(49, 1);
    expect(rim.length).toBeGreaterThan(0);
  });
  it("picks a readable number of sheets for hills, plains to peaks, and the coast", () => {
    for (const [lo, hi] of [[1800, 5200], [300, 5400], [0, 40], [600, 2100]]) { const l = levels(lo, hi); expect(l.length).toBeGreaterThan(4); expect(l.length).toBeLessThan(20); expect([...l].sort((a, b) => a - b)).toEqual(l); }
    expect(levels(0, 900, 14, true)[0]).toBe(1);
    expect(soften(new Float32Array(100).fill(7), 10, 10)[55]).toBeCloseTo(7);
  });
});
