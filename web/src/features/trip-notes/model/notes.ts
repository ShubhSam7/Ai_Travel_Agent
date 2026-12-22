import type { Leg, StopPlan, TravelLeg, TripPlan } from "@/shared/api/types";
import { chosenIndex } from "@/shared/budget/budget";

export const short = (n: string) => n.split(",")[0].trim();
const state = (n: string) => n.split(",").slice(1).join(",").trim() || "India";
const RIDE = /^(Train|Bus|Cab|Flight|Ferry|Walk):/;

export interface NoteDay {
  day: number;
  date?: string | null;
  title: string;
  items: string[];
  rides: Leg[];
  note?: string;
  stay?: string | null;
  cost: number;
  /** The place to show a photo of ("Kamru Fort, Himachal Pradesh"), or null when it would repeat yesterday's. */
  photo: string | null;
  caption: string;
}

/** The trip as pages of a travel notebook: one entry a day, each with its rides and, where it adds something, a photo. */
export function notebook(plan: TripPlan): NoteDay[] {
  const stops = plan.stops ?? [], req = plan.request, last = plan.days.length - 1;
  const legs: TravelLeg[] = plan.legs?.length ? plan.legs : [
    { from_name: req.origin, to_name: plan.destination, date: req.start_date, options: plan.outbound },
    { from_name: plan.destination, to_name: req.origin, date: plan.days.at(-1)?.date, options: plan.inbound },
  ];
  let leg = -1, here: StopPlan | undefined, shown = "";
  return plan.days.map((d, i) => {
    const moving = d.title.startsWith("Travel to ") || (i === last && legs.length > 0);
    if (moving) leg = i === last ? legs.length - 1 : leg + 1;
    const l = moving ? legs[leg] : undefined;
    if (moving && i < last && stops[leg]) here = stops[leg];
    const route = l?.options[chosenIndex(l)];
    // A sight named in the day's plan makes a better picture than the town again.
    const sight = here?.activities.find((a) => d.items.some((x) => x.toLowerCase().includes(a.name.toLowerCase())));
    const place = i === last ? null : sight ? `${sight.name}, ${state(here!.name)}` : here?.name ?? null;
    const photo = place && place !== shown ? place : null;
    if (photo) shown = photo;
    return {
      day: d.day, date: d.date, items: route ? d.items.filter((x) => !RIDE.test(x)) : d.items,
      title: l ? `${short(l.from_name)} to ${short(l.to_name)}` : d.title,
      rides: route?.legs ?? [], note: plan.ai?.day_notes.find((n) => n.day === d.day)?.note,
      stay: d.stay, cost: d.est_cost_inr, photo, caption: photo ? short(photo) : "",
    };
  });
}

/** Points for the hand-drawn route sketch, fitted into a w×h box with a margin. */
export function sketch(places: { name: string; lat: number; lon: number }[], w: number, h: number, pad = 34) {
  if (!places.length) return [];
  const lats = places.map((p) => p.lat), lons = places.map((p) => p.lon);
  const [x0, x1, y0, y1] = [Math.min(...lons), Math.max(...lons), Math.min(...lats), Math.max(...lats)];
  const sx = x1 - x0 || 1, sy = y1 - y0 || 1, k = Math.min((w - 2 * pad) / sx, (h - 2 * pad) / sy);
  const ox = (w - sx * k) / 2, oy = (h - sy * k) / 2;
  return places.map((p) => ({ name: short(p.name), x: Math.round(ox + (p.lon - x0) * k), y: Math.round(h - (oy + (p.lat - y0) * k)) }));
}

/** Places drawn almost on top of each other share one label ("Sangla · Chitkul · Kalpa"), so labels never overprint. */
export function labels(pts: { name: string; x: number; y: number }[], near = 26) {
  const out: { name: string; x: number; y: number }[] = [];
  for (const p of pts) {
    const hit = out.find((o) => Math.hypot(o.x - p.x, o.y - p.y) < near);
    if (hit) { if (!hit.name.split(" · ").includes(p.name)) hit.name += ` · ${p.name}`; } else out.push({ ...p });
  }
  return out;
}

/** A wobbly line through the points, like one drawn by hand. */
export function scribble(pts: { x: number; y: number }[]): string {
  return pts.reduce((d, p, i) => {
    if (!i) return `M${p.x} ${p.y}`;
    const a = pts[i - 1], mx = (a.x + p.x) / 2, my = (a.y + p.y) / 2, bend = (i % 2 ? 1 : -1) * 0.18;
    return `${d} Q${Math.round(mx - (p.y - a.y) * bend)} ${Math.round(my + (p.x - a.x) * bend)} ${p.x} ${p.y}`;
  }, "");
}

export const RIDE_ICON: Record<string, string> = { train: "🚆", bus: "🚌", cab: "🚕", flight: "✈️", ferry: "⛴️", walk: "🚶" };
