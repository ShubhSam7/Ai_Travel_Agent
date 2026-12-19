"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect } from "react";

import type { TripRequest } from "@/shared/api/types";
import { Badge } from "@/shared/ui/Badge";
import { Section } from "@/shared/ui/Section";
import { inr, inrRange, niceDate } from "@/shared/lib/format";
import { ensureTrip } from "@/shared/lib/myTrips";
import { useActiveSlug } from "@/shared/lib/activePlan";
import { usePlan } from "../api/planApi";
import { seasonTone } from "../model/display";
import { AiSummary } from "./AiSummary";
import { CriticNote } from "./CriticNote";
import { CostBreakdown } from "./CostBreakdown";
import { DayCard } from "./DayCard";
import { GroupTrips } from "./GroupTrips";
import { MetroBadge } from "./MetroBadge";
import { ProgressTimeline } from "./ProgressTimeline";
import { RouteOptions } from "./RouteOptions";
import { ShareBar } from "./ShareBar";
import { StopSection } from "./StopSection";

// Leaflet touches `window`, and it's heavy: load it only in the browser, only on this page.
const PlanMap = dynamic(() => import("./PlanMap"), { ssr: false, loading: () => <div className="map map--loading">Loading map…</div> });

/** Days for the "planning…" header: explicit days, else nights across stops + 1. */
function requestDays(req: TripRequest): number | string {
  if (req.days) return req.days;
  const nights = req.stops?.map((s) => s.nights);
  return nights?.length && nights.every((n) => n != null) ? nights.reduce((a, n) => a + (n ?? 0), 0) + 1 : "a few";
}

export function PlanView({ slug: initialSlug }: { slug: string }) {
  const slug = useActiveSlug(initialSlug); // a chat edit switches the page to the new version in place
  const { record, events, error } = usePlan(slug);
  const req0 = record?.slug === slug ? record.request : undefined; // not the old version's, right after a switch
  useEffect(() => {
    if (req0) ensureTrip(slug, req0); // opened from a link: show it in My Trips too
  }, [slug, req0]);

  if (error) {
    return (
      <div className="card center">
        <h2>Couldn’t load this plan</h2>
        <p className="muted">{error}</p>
        <Link className="btn" href="/">Plan a new trip</Link>
      </div>
    );
  }
  if (!record) return <div className="card center muted">Loading…</div>;

  const req = record.request;
  const reqStops = req.stops?.length ? req.stops.map((s) => s.place) : req.destination ? [req.destination] : [];
  if (record.status === "running" || !record.plan) {
    return (
      <div className="narrow">
        <h1 className="page-title">
          {req.origin} → {reqStops.length ? reqStops.join(" → ") : "somewhere great"}
        </h1>
        <p className="muted">
          {niceDate(req.start_date)} · {requestDays(req)} days · {req.travelers} traveller{req.travelers > 1 ? "s" : ""}
          {req.budget_inr ? ` · ${inr(req.budget_inr)}` : ""}
        </p>
        {record.status === "failed" ? (
          <div className="card">
            <h2>Planning failed</h2>
            <p className="muted">{record.error}</p>
            <Link className="btn" href={`/?from=${encodeURIComponent(slug)}`}>Edit and try again</Link>
          </div>
        ) : (
          <div className="card"><ProgressTimeline events={events} live /></div>
        )}
      </div>
    );
  }

  const plan = record.plan;
  const extras = record.extras ?? {};
  const stops = plan.stops ?? [];
  const multi = stops.length > 1;
  // Plans saved before multi-stop support have outbound/inbound but no legs.
  const legs = plan.legs?.length
    ? plan.legs
    : [
        { from_name: req.origin, to_name: plan.destination, date: req.start_date, options: plan.outbound },
        { from_name: plan.destination, to_name: req.origin, date: plan.days[plan.days.length - 1]?.date, options: plan.inbound },
      ];
  const short = (n: string) => n.split(",")[0];
  const budgetPP = req.budget_inr ? Math.round(req.budget_inr / req.travelers) : null;
  const toc = [
    ["travel", "Travel"], ["itinerary", "Itinerary"], ["map", "Map"],
    ...stops.map((s, i) => [`stop-${i + 1}`, short(s.name)]),
    ["group-trips", "Group trips"], ["budget", "Budget"],
  ];

  return (
    <article className="plan">
      <header className="hero">
        <div>
          <p className="hero__kicker">{multi ? `${stops.length}-stop trip` : "Trip plan"}</p>
          <h1 className="page-title">{[req.origin, ...stops.map((s) => s.name)].map(short).join(" → ")}</h1>
          <p className="muted">
            {niceDate(req.start_date)} – {niceDate(plan.days[plan.days.length - 1]?.date)} · {plan.days.length} days · {req.travelers} traveller
            {req.travelers > 1 ? "s" : ""}
          </p>
        </div>
        <div className="hero__stats">
          <div className="stat">
            <span className="muted small">Season</span>
            <span className="stat__badges">
              {stops.map((s) => s.season && (
                <Badge key={s.name} tone={seasonTone(s.season)}>{multi ? `${short(s.name)}: ` : ""}{s.season.label} {s.season.score}/10</Badge>
              ))}
            </span>
          </div>
          {plan.total_cost && (
            <div className="stat">
              <span className="muted small">Estimated total</span>
              <strong className="big">{inrRange(plan.total_cost.low_inr, plan.total_cost.high_inr)}</strong>
              {req.budget_inr ? <span className="muted small">budget {inr(req.budget_inr)}</span> : null}
            </div>
          )}
        </div>
      </header>

      <div className="metro-row small">
        <span className="muted">Metro:</span>
        <MetroBadge metro={plan.origin_metro} />
        {plan.origin_metro && <span className="muted">in {plan.origin_metro.city}</span>}
        {stops.map((s) => s.metro && (
          <span key={s.name}><MetroBadge metro={s.metro} /> <span className="muted">in {short(s.name)}</span></span>
        ))}
      </div>

      <ShareBar slug={slug} />

      {plan.parent && (
        <p className="muted small">
          Updated from <Link href={`/p/${plan.parent}`}>the previous version</Link>
        </p>
      )}

      <AiSummary ai={plan.ai} />
      <CriticNote review={plan.review} />

      {plan.warnings.length > 0 && (
        <div className="alert" role="note">
          {plan.warnings.map((w) => <p key={w}>⚠️ {w}</p>)}
        </div>
      )}

      <nav className="toc no-print">
        {toc.map(([id, label]) => <a key={id} href={`#${id}`}>{label}</a>)}
      </nav>

      <Section id="travel" title={multi ? "Getting around: every leg" : "Getting there & back"}>
        <RouteOptions legs={legs} travelers={req.travelers} />
      </Section>

      <Section id="itinerary" title="Day by day">
        <div className="stack">
          {plan.days.map((d) => <DayCard key={d.day} day={d} note={plan.ai?.day_notes.find((n) => n.day === d.day)?.note} />)}
        </div>
      </Section>

      {stops.length > 0 && (
        <Section id="map" title={multi ? "Your route" : `Around ${short(stops[0].name)}`}
          aside={<span className="legend small"><i className="dot dot--dest" /> stops <i className="dot dot--stay" /> stays <i className="dot dot--act" /> things to do</span>}>
          <PlanMap origin={extras.origin} stops={stops} />
        </Section>
      )}

      {stops.map((s, i) => (
        <StopSection key={s.name} stop={s} index={i} multi={multi}
                     save={{ slug, tripTitle: [plan.request.origin, ...stops.map((x) => x.name)].map((n) => n.split(",")[0]).join(" → ") }} />
      ))}

      <Section id="group-trips" title="Join a group trip">
        <GroupTrips trips={plan.group_trips ?? []} budgetPerPerson={budgetPP} />
      </Section>

      {plan.total_cost && (
        <Section id="budget" title="Budget">
          <CostBreakdown parts={plan.cost_breakdown} total={plan.total_cost} budget={req.budget_inr} />
        </Section>
      )}

      <details className="card no-print">
        <summary>How this plan was made</summary>
        <ProgressTimeline events={events} live={false} />
      </details>

      <p className="center no-print">
        <Link className="btn btn--primary" href="/">Plan another trip</Link>
      </p>
    </article>
  );
}
