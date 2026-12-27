import type { DayPlan, Leg, RouteOption, StopPlan, TravelLeg, TripPlan } from "@/shared/api/types";
import { chosenIndex } from "@/shared/budget/budget";
import { blockedReason } from "@/shared/lib/blocked";
import { kmBetween, type LonLat } from "./terrain";

/** One stretch of the journey, from GET /api/plans/{slug}/atlas. */
export interface Segment {
  leg: number;
  i: number;
  mode: Leg["mode"] | null;
  from: string;
  to: string;
  a: LonLat | null;
  b: LonLat | null;
  km?: number;
  path?: LonLat[];
}
export interface AtlasData { origin: LonLat | null; segments: Segment[]; complete: boolean }

/** A place on the timeline. `order`: the segments (by position) that touch it, lit up when it's selected. */
export interface TripNode {
  id: string;
  kind: "overview" | "origin" | "gateway" | "stop" | "home";
  no: string;
  name: string;
  at?: LonLat;
  order: number[];
  leg: number;
  stop?: StopPlan;
  stopIndex?: number;
  inn?: Leg;
  out?: Leg;
  days: DayPlan[];
}

const short = (n: string) => n.split(",")[0].trim();
const GATEWAY_KM = 25; // a station in the same town is part of the stop, not a place of its own

export const pick = (leg: TravelLeg | undefined): RouteOption | undefined => (leg ? leg.options[chosenIndex(leg)] : undefined);

/** The trip as one ordered list of places: overview, start, each change of transport, each stop, and home. */
export function tripNodes(plan: TripPlan, data: AtlasData): TripNode[] {
  const travel = plan.days.map((d, i) => (d.title.startsWith("Travel to ") ? i : -1)).filter((i) => i >= 0);
  const head = plan.days.findIndex((d) => d.title === "Head home"), homeward = head < 0 ? plan.days.length - 1 : head;
  const dayAt = (i: number) => travel[i] ?? homeward;
  // A long journey reaches the stop a day or two after setting off: the stop's own date says when.
  const hereAt = (i: number) => { const d = plan.days.findIndex((x) => x.date && x.date === plan.stops[i].arrive); return d > dayAt(i) ? d : dayAt(i); };
  const origin = short(plan.legs[0]?.from_name ?? plan.request.origin), home = data.origin ?? undefined;
  const list: Omit<TripNode, "id" | "no">[] = [{ kind: "origin", name: origin, at: home, order: [0], leg: 0, days: plan.days.slice(0, 1) }];
  const pos = (leg: number) => data.segments.map((s, k) => ({ s, k })).filter((x) => x.s.leg === leg);
  plan.legs.forEach((leg, li) => {
    const segs = pos(li), legs = pick(leg)?.legs ?? [], stop = plan.stops[li];
    const ends = [li ? ([plan.stops[li - 1].lon, plan.stops[li - 1].lat] as LonLat) : home, stop ? ([stop.lon, stop.lat] as LonLat) : home].filter(Boolean) as LonLat[];
    const dayIdx = li < plan.stops.length ? dayAt(li) : homeward;
    segs.slice(0, -1).forEach(({ s, k }, n) => {
      if (s.mode === "walk" || !s.b || ends.some((e) => kmBetween(e, s.b!) < GATEWAY_KM)) return;
      const next = segs.slice(n + 1).find((x) => x.s.mode !== "walk");
      if (!next) return;
      list.push({ kind: "gateway", name: s.to, at: s.b, order: [k, next.k], leg: li, inn: legs[s.i], out: legs[next.s.i],
                  days: stop && hereAt(li) > dayIdx ? [] : plan.days.slice(dayIdx, dayIdx + 1) }); // on a longer journey the day of a change isn't known
    });
    const last = segs.at(-1)?.k ?? 0;
    if (stop) list.push({ kind: "stop", name: short(stop.name), at: [stop.lon, stop.lat], order: [last, last + 1], leg: li, stop, stopIndex: li, days: plan.days.slice(hereAt(li), Math.max(dayAt(li + 1), hereAt(li) + 1)) });
    else list.push({ kind: "home", name: origin, at: home, order: [last], leg: li, days: plan.days.slice(-1) });
  });
  return [{ id: "overview", kind: "overview", no: "", name: "Overview", order: [], leg: -1, days: [] },
          ...list.map((n, i) => ({ ...n, id: `${n.kind}-${i}`, no: String(i + 1).padStart(2, "0") }))];
}

/** The first sentences of a text, up to about `max` characters. "7.5 km" is not the end of a sentence. */
export function lead(text: string | undefined, max = 210): string {
  const parts = (text ?? "").trim().split(/(?<=[.!?])\s+(?=[A-Z₹“"])/);
  let out = parts[0] ?? "";
  for (const next of parts.slice(1)) {
    if (out.length + next.length + 1 > max) break; // stop here: a later short sentence would make no sense on its own
    out += ` ${next}`;
  }
  return out;
}

/** Changes worth suggesting for this trip; each is sent to the trip assistant as it reads. */
export function suggestions(plan: TripPlan): string[] {
  const stops = plan.stops.map((s) => short(s.name)), back = pick(plan.legs.at(-1));
  const flies = back?.legs.some((l) => l.mode === "flight"), flight = plan.legs.at(-1)?.options.some((o) => o.legs.some((l) => l.mode === "flight"));
  const ideas = (plan.ideas ?? []).flatMap((i) => i.ask ?? []);
  if (ideas.length) return ideas.slice(0, 4);
  const reason = blockedReason(plan), need = reason?.match(/at least (\d+) days/)?.[1];
  if (reason) return [need ? `Make it ${need} days` : "Make it two days longer", "Suggest a closer place"];
  return [
    stops.length > 2 && `Drop ${stops[1]}, add that night to ${stops[0]}`,
    !flies && flight && "Fly on the way home",
    flies && "Take the train on the way home",
    "Find quieter stays",
    "Reduce the overall budget",
    plan.days.length > 3 && "Make it one day shorter",
  ].filter((x): x is string => Boolean(x)).slice(0, 4);
}
