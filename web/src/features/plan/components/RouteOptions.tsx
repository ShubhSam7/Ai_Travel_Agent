"use client";

import { useState } from "react";

import type { RouteOption, TravelLeg } from "@/shared/api/types";
import { Badge } from "@/shared/ui/Badge";
import { duration, inr, inrRange, niceDate } from "@/shared/lib/format";
import { Icon } from "@/shared/ui/Icon";

const TONE = { Cheapest: "good", Fastest: "accent", Comfort: "info" } as const;

function RouteCard({ opt, travelers, inPlan }: { opt: RouteOption; travelers: number; inPlan: boolean }) {
  const mins = opt.duration_min ?? opt.legs.reduce((s, l) => s + (l.duration_min ?? 0), 0);
  return (
    <article className={`route${inPlan ? " route--picked" : ""}`}>
      <header className="route__head">
        <Badge tone={TONE[opt.label as keyof typeof TONE] ?? "neutral"}>{opt.label}</Badge>
        {opt.via && !opt.label.startsWith("Via ") && <Badge tone="neutral">Via {opt.via}</Badge>}
        {inPlan && <Badge tone="neutral">In your plan</Badge>}
        <span className="route__modes" aria-label={opt.legs.map((l) => l.mode).join(" then ")}>
          {opt.legs.map((l, i) => <Icon key={i} name={l.mode} size={17} />)}
        </span>
        <span className="route__sum">
          {opt.group_cost && <strong>{inrRange(opt.group_cost.low_inr, opt.group_cost.high_inr)}</strong>}
          <span className="muted"> {travelers > 1 ? `for ${travelers}` : ""} · {duration(mins)}</span>
        </span>
      </header>
      {opt.note && <p className="route__note small">{opt.note}</p>}
      <ol className="legs">
        {opt.legs.map((l, i) => (
          <li key={i} className="leg">
            <span className="leg__icon"><Icon name={l.mode} size={18} /></span>
            <div className="leg__body">
              <div className="leg__route">
                {l.from_place} → {l.to_place}
              </div>
              <div className="leg__meta muted">
                {[l.operator, l.depart && `dep ${l.depart}`, duration(l.duration_min), `${inrRange(l.cost.low_inr, l.cost.high_inr)} ${l.mode === "cab" ? "per car" : "pp"}`]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
              {l.notes && <div className="leg__notes small">{l.notes}</div>}
            </div>
            {l.booking_url && (
              <a className="btn btn--small" href={l.booking_url} target="_blank" rel="noopener noreferrer">
                {l.mode === "train" ? "IRCTC" : l.mode === "bus" ? "redBus" : "Book"}
              </a>
            )}
          </li>
        ))}
      </ol>
    </article>
  );
}

export function RouteOptions({ legs, travelers }: { legs: TravelLeg[]; travelers: number }) {
  const [tab, setTab] = useState(0);
  const leg = legs[tab];
  const short = (n: string) => n.split(",")[0];
  const cheapest = (l: TravelLeg) => l.options[0]?.group_cost?.low_inr;
  if (!leg) return <p className="empty">No travel legs.</p>;
  return (
    <div>
      <div className="tabs" role="tablist">
        {legs.map((l, i) => (
          <button key={i} role="tab" aria-selected={tab === i} className={tab === i ? "on" : ""} onClick={() => setTab(i)}>
            {short(l.from_name)} → {short(l.to_name)}
            {l.date ? <span className="muted"> · {niceDate(l.date, { day: "numeric", month: "short" })}</span> : null}
            {cheapest(l) ? <span className="muted"> · from {inr(cheapest(l)!)}</span> : null}
          </button>
        ))}
      </div>
      {leg.options.length ? (
        <div className="routes">
          {leg.options.map((o, i) => (
            <RouteCard key={o.label} opt={o} travelers={travelers} inPlan={i === (leg.chosen ?? 0) && leg.options.length > 1} />
          ))}
        </div>
      ) : (
        <p className="empty">No train or bus route found automatically. Try a nearby city or check flights.</p>
      )}
      <p className="muted small">
        Train times are live from RailRadar where marked, otherwise from a 2016 timetable, so check on IRCTC before booking. Flight times and all fares are estimates; use Book for live prices.
      </p>
    </div>
  );
}
