"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect } from "react";

import type { StopPlan, TravelLeg, TripPlan } from "@/shared/api/types";
import { usePlan } from "@/shared/api/usePlan";
import { chosenIndex, overBudget } from "@/shared/budget/budget";
import { useActiveSlug } from "@/shared/lib/activePlan";
import { blockedReason } from "@/shared/lib/blocked";
import { inr, MONTH_NAMES, MONTHS, niceDate, typical } from "@/shared/lib/format";
import { ensureTrip } from "@/shared/lib/myTrips";
import { BlockedNotice } from "@/shared/ui/BlockedNotice";
import { Icon } from "@/shared/ui/Icon";
import { Ideas } from "@/shared/ui/Ideas";
import { Credit, PlaceFigure, usePhoto } from "@/shared/ui/PlacePhoto";
import { ProgressTimeline } from "@/shared/ui/ProgressTimeline";
import { Shaping } from "@/shared/ui/Shaping";
import { StayCard } from "@/shared/ui/StayCard";
import { CriticNote } from "./CriticNote";
import { DayCard } from "./DayCard";
import { GroupTrips } from "./GroupTrips";
import { PlanBudget } from "./PlanBudget";
import { RouteOptions } from "./RouteOptions";
import { ShareButtons } from "./ShareBar";
import { StopSection } from "./StopSection";

// Leaflet touches `window`, and it's heavy: load it only in the browser, only on this page.
const PlanMap = dynamic(() => import("./PlanMap"), { ssr: false, loading: () => <div className="map map--loading">Loading map…</div> });
const short = (n: string) => n.split(",")[0];

/** The complete written guide to a trip: every day, ride, stay, sight, the weather and the costs. */
export function PlanView({ slug: initialSlug }: { slug: string }) {
  const slug = useActiveSlug(initialSlug); // a chat edit switches the page to the new version in place
  const { record, events, error } = usePlan(slug);
  if (error) return <div className="a-root a-wrap"><header><h1>Couldn’t load this trip</h1><p>{error}</p></header><Link className="a-btn pri" href="/">Plan a new trip</Link></div>;
  if (!record) return <div className="a-root a-wrap"><p className="a-mut" role="status"><span className="a-spin" />Opening your itinerary…</p></div>;
  if (!record.plan) return <div className="a-root"><Shaping slug={slug} record={record} events={events} /></div>;

  const plan = record.plan, req = plan.request;
  // Plans saved before multi-stop support have outbound/inbound but no legs.
  const legs: TravelLeg[] = plan.legs?.length ? plan.legs : [
    { from_name: req.origin, to_name: plan.destination, date: req.start_date, options: plan.outbound },
    { from_name: plan.destination, to_name: req.origin, date: plan.days.at(-1)?.date, options: plan.inbound },
  ];
  if (blockedReason(plan)) return <Blocked slug={record.slug} plan={plan} legs={legs} />;
  return <Feed slug={record.slug} plan={plan} legs={legs} origin={record.extras?.origin} progress={events.length > 0 && <ProgressTimeline events={events} live={false} />} />;
}

/** A trip the final check stopped: why, what was found, and how to change it. No day plan, stays or total to follow. */
function Blocked({ slug, plan, legs }: { slug: string; plan: TripPlan; legs: TravelLeg[] }) {
  const stops = plan.stops ?? [], notes = plan.warnings.filter((w) => !w.startsWith(blockedReason(plan)!));
  useEffect(() => { ensureTrip(slug, plan.request, { place: stops[0]?.name, stops: stops.length, days: plan.request.days ?? plan.days.length }); }, [slug, plan, stops]);
  return (
    <div className="a-root a-wrap">
      <header><h1>{short(plan.request.origin)} to {short(stops.at(-1)?.name ?? plan.destination)}</h1></header>
      <BlockedNotice plan={plan} slug={slug} />
      {notes.length > 0 && <ul className="a-list" style={{ marginTop: 18 }}>{notes.map((w) => <li key={w}>{w}</li>)}</ul>}
      <div style={{ marginTop: 18 }}><CriticNote review={plan.review} /></div>
      <section className="a-blk" id="travel"><h2>Routes we checked</h2><RouteOptions legs={legs} travelers={plan.request.travelers} /></section>
    </div>
  );
}

function Feed({ slug, plan, legs, origin, progress }: { slug: string; plan: TripPlan; legs: TravelLeg[]; origin?: { name: string; lat: number; lon: number }; progress: React.ReactNode }) {
  const stops = plan.stops ?? [], people = plan.request.travelers, cost = plan.total_cost, mid = cost ? typical(cost) : null;
  const from = short(legs[0]?.from_name ?? plan.request.origin), title = `${from} to ${short(stops.at(-1)?.name ?? plan.destination)}`;
  const trip = { slug, title: [plan.request.origin, ...stops.map((s) => s.name)].map(short).join(" → ") };
  useEffect(() => { ensureTrip(slug, plan.request, { place: stops[0]?.name, stops: stops.length, days: plan.days.length, cost: mid }); }, [slug, plan, stops, mid]);
  const cover = usePhoto(stops.length ? stops[stops.length > 1 ? 1 : 0].name : plan.destination), start = plan.days[0]?.date, end = plan.days.at(-1)?.date;

  // "Travel to …" days take the legs in order; "Head home" takes the last one.
  let leg = -1;
  const days = plan.days.map((d, i) => {
    const homeward = d.title === "Head home";
    const moving = d.title.startsWith("Travel to ") || homeward;
    if (moving) leg = homeward ? legs.length - 1 : leg + 1;
    const l = moving ? legs[leg] : undefined, stop = moving && !homeward ? stops[leg] : undefined;
    return { d, route: l?.options[chosenIndex(l)], title: l ? `${short(l.from_name)} to ${short(l.to_name)}` : d.title, photo: stop?.name };
  });
  const sights = [...new Map(stops.flatMap((s) => s.activities.filter((a) => a.season_ok && a.category !== "food").slice(0, 3).map((a) => [a.name, { a, s }] as const))).values()].slice(0, 6);
  const reddit = [...new Map(stops.flatMap((s) => s.insights).filter((i) => i.source === "reddit" && i.source_url).map((i) => [i.text, i])).values()].slice(0, 4);
  const month = stops.find((s) => s.season)?.season?.month;
  const choices = legs.filter((l) => l.options.length > 1), found = stops.filter((s) => s.stays.length || s.activities.length || s.insights.length || s.web_finds.length);

  return (
    <div className="a-root">
      <div className="a-cover" style={cover ? { backgroundImage: `url("${cover.src}")` } : undefined}>
        <div className="in">
          <span className="a-lab">{stops.length > 1 ? `${stops.length}-stop journey` : "Your journey"}</span>
          <h1>{title}</h1>
          <div className="a-meta a-num">
            {start && <span>{niceDate(start, { day: "numeric", month: "short" })} – {niceDate(end, { day: "numeric", month: "short", year: "numeric" })}</span>}
            <span>{plan.days.length} days</span><span>{people} traveller{people > 1 ? "s" : ""}</span>{mid != null && <span>about {inr(mid)}</span>}
          </div>
          <div className="a-row">
            <Link className="a-btn pri" href={`/p/${slug}/atlas`}><Icon name="peak" /> Explore in 3D</Link>
            <ShareButtons slug={slug} title={title} />
            <Link className="a-btn" href={`/p/${slug}/atlas#ask`}>Edit itinerary</Link>
          </div>
        </div>
        {cover && <span className="a-credit"><Credit photo={cover} /></span>}
      </div>

      <div className="a-feed">
        <div style={{ minWidth: 0 }}>
          <p className="a-intro">{plan.ai?.overview ?? `${plan.days.length} days from ${from} to ${stops.map((s) => short(s.name)).join(", ")}.`}</p>
          {plan.parent && <p className="a-sm a-mut" style={{ marginTop: 14 }}>Updated from <Link href={`/p/${plan.parent}`}>the previous version</Link>.</p>}
          <div style={{ marginTop: 18 }}><CriticNote review={plan.review} /></div>
          {(plan.ideas?.length ?? 0) > 0 && <div className="a-card a-ice" id="ideas"><div className="a-h"><Icon name="alert" /> {inr(overBudget(plan) ?? 0)} over your budget</div><Ideas ideas={plan.ideas} title="Ways to make it fit" /></div>}
          {(plan.warnings.length > 0 || (plan.ai?.watch_outs.length ?? 0) > 0) && (
            <div className="a-card a-ice"><div className="a-h"><Icon name="alert" /> Good to know before you go</div>
              <ul className="a-list">{[...new Set([...(plan.ai?.watch_outs ?? []), ...plan.warnings])].map((w) => <li key={w}>{w}</li>)}</ul></div>
          )}

          {days.map((x) => <DayCard key={x.d.day} day={x.d} people={people} route={x.route} title={x.title} photo={x.photo} note={plan.ai?.day_notes.find((n) => n.day === x.d.day)?.note} />)}

          {choices.length > 0 && <section className="a-blk" id="travel"><h2>Other ways to travel</h2><RouteOptions legs={choices} travelers={people} /></section>}

          {stops.some((s) => s.stays.length) && (
            <section className="a-blk" id="stays"><h2>Stays chosen for you</h2><div className="a-figs">
              {stops.map((s, i) => { const stay = s.stays.find((x) => x.name === s.stay_pick) ?? s.stays[0]; return stay && <StayCard key={s.name} stay={stay} city={s.name} trip={trip} seed={i + 1} />; })}
            </div></section>
          )}

          {sights.length > 0 && (
            <section className="a-blk" id="sights"><h2>Worth your time</h2><div className="a-figs">
              {sights.map(({ a, s }, i) => (
                <article key={a.name} className="a-fig"><PlaceFigure place={`${a.name}, ${s.name.split(",").slice(1).join(",").trim() || "India"}`} seed={i} caption />
                  <div><h3>{a.source_url ? <a href={a.source_url} target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>{a.name}</a> : a.name}</h3><p>{a.category[0].toUpperCase() + a.category.slice(1)}{a.distance_km != null && `, ${a.distance_km} km from ${short(s.name)}`}.{a.season_note ? ` ${a.season_note}` : ""}</p></div></article>
              ))}
            </div></section>
          )}

          {stops.some((s) => s.season) && (
            <section className="a-blk" id="weather"><h2>Weather{month ? ` in ${MONTH_NAMES[month - 1]}` : ""}</h2><div className="a-wx">{stops.map((s) => s.season && <Weather key={s.name} stop={s} />)}</div></section>
          )}

          {(plan.ai?.top_tips.length ?? 0) > 0 && <section className="a-blk"><h2>Best tips</h2><ul className="a-list">{plan.ai!.top_tips.map((t) => <li key={t.text}>{t.text}{t.source_url && <> <a href={t.source_url} target="_blank" rel="noopener noreferrer">Source</a></>}</li>)}</ul></section>}
          {!plan.ideas && (plan.ai?.savings.length ?? 0) > 0 && <section className="a-blk"><h2>Ways to save</h2><ul className="a-list">{plan.ai!.savings.map((t) => <li key={t}>{t}</li>)}</ul></section>}
          {reddit.length > 0 && <section className="a-blk"><h2>From travellers on Reddit</h2>{reddit.map((t) => <blockquote key={t.text} className="a-quote">{t.text.length > 190 ? `${t.text.slice(0, 190).replace(/\s\S*$/, "")}…` : t.text} <a href={t.source_url!} target="_blank" rel="noopener noreferrer">Read the thread</a></blockquote>)}</section>}

          {stops.length > 0 && <section className="a-blk no-print" id="map"><h2>Street map</h2><PlanMap origin={origin} stops={stops} /></section>}

          {(found.length > 0 || (plan.group_trips?.length ?? 0) > 0 || progress) && <section className="a-blk" id="places"><h2>Everything we found</h2>
            {found.map((s) => <details key={s.name} className="a-more"><summary>{short(s.name)}: all stays, sights and tips</summary><StopSection stop={s} index={stops.indexOf(s)} multi={stops.length > 1} save={{ slug, tripTitle: trip.title }} /></details>)}
            {(plan.group_trips?.length ?? 0) > 0 && <details className="a-more"><summary>Group trips you could join</summary><GroupTrips trips={plan.group_trips!} budgetPerPerson={plan.request.budget_inr ? Math.round(plan.request.budget_inr / people) : null} /></details>}
            {progress && <details className="a-more no-print"><summary>How this plan was made</summary>{progress}</details>}
          </section>}
        </div>

        {cost && <aside className="a-aside" id="budget"><div className="a-card" style={{ margin: 0, padding: "22px 24px" }}><PlanBudget slug={slug} plan={plan} legs={legs} /></div></aside>}
      </div>
    </div>
  );
}

function Weather({ stop }: { stop: StopPlan }) {
  const s = stop.season!, closed = stop.activities.filter((a) => !a.season_ok).slice(0, 3).map((a) => a.name);
  return (
    <div className="a-card a-ice" style={{ margin: 0 }}>
      <div className="a-h"><Icon name={(s.avg_min_c ?? 99) <= 4 ? "snow" : "sun"} /> {short(stop.name)}</div>
      {s.avg_min_c != null && s.avg_max_c != null && <strong className="a-num">{Math.round(s.avg_min_c)}° to {Math.round(s.avg_max_c)}°C</strong>}
      <p>{MONTHS[s.month - 1]}: {s.label.toLowerCase()}, {s.score}/10.{s.avg_rain_mm != null ? ` About ${Math.round(s.avg_rain_mm)} mm of rain.` : ""} {s.reasons.slice(0, 2).join(". ")}{s.reasons.length ? "." : ""}{closed.length ? ` Closed now: ${closed.join(", ")}.` : ""}</p>
    </div>
  );
}
