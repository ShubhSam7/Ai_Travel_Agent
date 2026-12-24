import { blockedReason } from "./blocked";
import { typical } from "./format";
import type { PlanRecord } from "@/shared/api/types";

const inrFmt = new Intl.NumberFormat("en-IN");
const short = (p: string) => p.split(",")[0].trim();

export interface ShareSummary {
  title: string; // "Lalitpur → Tawang · 10 days · ~₹80,000"
  description: string;
  route: string;
  facts: string[]; // ["10 days", "3 travellers", "~₹80,000"]
}

/** Route text for a preview: every stop when it fits, else first → … → last. */
export function routeText(origin: string, stops: string[], max = 5): string {
  const all = [origin, ...stops].map(short).filter(Boolean);
  return (all.length <= max ? all : [...all.slice(0, 2), "…", all[all.length - 1]]).join(" → ");
}

/** Text for link previews (WhatsApp, X, Slack) of a shared plan. Works while the plan is still running. */
export function shareSummary(record: PlanRecord | null): ShareSummary {
  if (!record) {
    return { title: "TripPlanner · India trip plan", description: "Routes, stays, season and a day-by-day plan for an India trip.",
             route: "India trip plan", facts: [] };
  }
  const req = record.request;
  const stops = req.stops?.length ? req.stops.map((s) => s.place) : req.destination ? [req.destination] : [];
  const route = routeText(req.origin, stops);
  const blocked = blockedReason(record.plan), total = blocked ? null : record.plan?.total_cost;
  const cost = total ? typical(total) : req.budget_inr ?? null;
  const facts = [
    req.days ? `${req.days} days` : null,
    `${req.travelers} traveller${req.travelers > 1 ? "s" : ""}`,
    cost ? `${total ? "~" : "budget "}₹${inrFmt.format(cost)}` : null,
  ].filter((x): x is string => Boolean(x));
  const stopsText = blocked ? `This trip doesn’t work yet: ${blocked}.` : record.plan?.stops?.length
    ? `${record.plan.stops.length} stop${record.plan.stops.length > 1 ? "s" : ""}: trains, buses and flights for every leg, stays, things to do and a day-by-day plan.`
    : "Routes, stays, season and a day-by-day plan.";
  return { title: [route, ...facts].join(" · "), description: stopsText, route, facts };
}
