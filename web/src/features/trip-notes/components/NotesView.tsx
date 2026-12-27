"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import type { TripPlan } from "@/shared/api/types";
import { usePlan } from "@/shared/api/usePlan";
import { blockedReason } from "@/shared/lib/blocked";
import { inr, niceDate, typical } from "@/shared/lib/format";
import { Credit, usePhoto } from "@/shared/ui/PlacePhoto";
import { labels, type NoteDay, notebook, RIDE_ICON, scribble, short, sketch } from "../model/notes";

/** The itinerary as handwritten travel notes with photos, made to be saved as a PDF and sent to anyone. */
export function NotesView({ slug, print }: { slug: string; print: boolean }) {
  const { record, error } = usePlan(slug);
  if (error) return <p className="n-msg">Couldn’t open this trip: {error}</p>;
  if (!record?.plan) return <p className="n-msg" role="status">Opening your notes…</p>;
  const blocked = blockedReason(record.plan);
  if (blocked) return <p className="n-msg">No notes for this trip yet. {blocked}. <Link href={`/p/${slug}`}>Back to the trip</Link></p>;
  return <Notebook slug={slug} plan={record.plan} origin={record.extras?.origin} print={print} />;
}

function Notebook({ slug, plan, origin, print }: { slug: string; plan: TripPlan; origin?: { name: string; lat: number; lon: number }; print: boolean }) {
  const days = notebook(plan), stops = plan.stops ?? [], people = plan.request.travelers;
  const title = [plan.request.origin, ...stops.map((s) => s.name)].map(short).filter((x, i, a) => a.indexOf(x) === i);
  const start = plan.days[0]?.date, end = plan.days.at(-1)?.date;
  const mid = plan.total_cost ? typical(plan.total_cost) : null;
  const places = [...new Set([...stops.map((s) => s.name), ...days.flatMap((d) => (d.photo ? [d.photo] : []))])];
  const ready = useReadyToPrint(print);
  const savings = plan.ideas?.map((i) => i.text) ?? plan.ai?.savings ?? []; // trips made before `ideas` had the AI's own tips
  const before = [...new Set([...(plan.ai?.watch_outs ?? []), ...plan.warnings])].slice(0, 6);

  return (
    <div className="n-root">
      <div className="n-bar no-print">
        <Link href={`/p/${slug}`}>← Back to the trip</Link>
        <span>{ready ? "Pick “Save as PDF” as the printer, then share the file with anyone." : "Getting the photos ready…"}</span>
        <button type="button" onClick={() => window.print()}>Save as PDF</button>
      </div>

      <article className="n-paper">
        <section className="n-cover">
          <p className="n-kicker">our trip notes ✎</p>
          <h1>{title.join(" → ")}</h1>
          <svg className="n-squiggle" viewBox="0 0 300 14" aria-hidden><path d="M2 9 C40 2, 70 14, 110 7 S180 2, 220 8 S280 12, 298 5" /></svg>
          <p className="n-facts">
            {start && <>{niceDate(start, { day: "numeric", month: "short" })} – {niceDate(end, { day: "numeric", month: "short", year: "numeric" })} · </>}
            {plan.days.length} days · {people === 1 ? "just me" : `${people} of us`}{mid != null && <> · about {inr(mid)} all in</>}
          </p>
          <div className="n-collage">
            {stops.slice(0, 3).map((s, i) => <Polaroid key={s.name} place={s.name} caption={short(s.name)} tilt={[-4, 3, -2][i]} big={i === 0} />)}
          </div>
          <RouteSketch origin={origin} plan={plan} />
          {plan.ai?.overview && <p className="n-overview">{plan.ai.overview}</p>}
        </section>

        {before.length > 0 && <Sticky title="Before we go!" items={before} tone="yellow" />}

        {days.map((d, i) => <Day key={d.day} d={d} people={people} side={i % 2 ? "left" : "right"} />)}

        <div className="n-pair">
          {(plan.ai?.top_tips.length ?? 0) > 0 && <Sticky title="Best tips" items={plan.ai!.top_tips.slice(0, 5).map((t) => t.text)} tone="blue" />}
          {savings.length > 0 && <Sticky title={plan.ideas ? "Ways to make it fit" : "Ways to save"} items={savings.slice(0, 5)} tone="green" />}
        </div>

        {plan.total_cost && (
          <section className="n-ledger">
            <h2>Money</h2>
            <ul>
              {Object.entries(plan.cost_breakdown).map(([k, c]) => <li key={k}><span>{k[0].toUpperCase() + k.slice(1)}</span><span>{inr(c.low_inr)} – {inr(c.high_inr)}</span></li>)}
              <li className="n-total"><span>Total for {people}</span><span>{inr(plan.total_cost.low_inr)} – {inr(plan.total_cost.high_inr)}</span></li>
              {people > 1 && <li><span>Each of us</span><span>about {inr((mid ?? 0) / people)}</span></li>}
            </ul>
          </section>
        )}

        <footer className="n-foot">
          <p>Planned with TripPlanner. The live trip, with bookings and maps: <span className="n-url">{typeof window === "undefined" ? `/p/${slug}` : `${window.location.origin}/p/${slug}`}</span></p>
          <p className="n-credits">Photos: {places.map((p) => <PhotoCredit key={p} place={p} />)}</p>
        </footer>
      </article>
    </div>
  );
}

function Day({ d, people, side }: { d: NoteDay; people: number; side: "left" | "right" }) {
  return (
    <section className="n-day">
      <header>
        <span className="n-num">Day {d.day}</span>
        {d.date && <span className="n-date">{niceDate(d.date, { weekday: "short", day: "numeric", month: "short" })}</span>}
      </header>
      <h2>{d.title}</h2>
      {d.rides.length > 0 && (
        <div className="n-ticket">
          {d.rides.map((r, i) => (
            <p key={i}>
              <span aria-hidden>{RIDE_ICON[r.mode] ?? "•"}</span> <b>{r.mode[0].toUpperCase() + r.mode.slice(1)}</b> {short(r.from_place)} → {short(r.to_place)}
              {r.depart && <> · leaves {r.depart.slice(11, 16) || r.depart}</>}
              {r.duration_min ? <> · {Math.floor(r.duration_min / 60)}h{r.duration_min % 60 ? ` ${r.duration_min % 60}m` : ""}</> : null}
              {r.operator && <span className="n-op"> ({r.operator})</span>}
            </p>
          ))}
        </div>
      )}
      {d.photo && <Float side={side}><Polaroid place={d.photo} caption={d.caption} tilt={side === "right" ? 3 : -3} /></Float>}
      {d.items.length > 0 && <ul className="n-todo">{d.items.map((x, i) => <li key={i}>{x}</li>)}</ul>}
      {d.note && <p className="n-aside">↳ {d.note}</p>}
      <p className="n-meta">
        {d.stay && <span>🛏 {d.stay}</span>}
        {d.cost > 0 && <span className="n-cost">≈ {inr(d.cost)}{people > 1 ? ` for ${people}` : ""}</span>}
      </p>
    </section>
  );
}

/** A day's photo beside its notes; nothing at all when no photo of the place exists. */
function Float({ side, children }: { side: "left" | "right"; children: React.ReactElement<{ place: string }> }) {
  const photo = usePhoto(children.props.place);
  return photo ? <div className={`n-float n-${side}`}>{children}</div> : null;
}

function Polaroid({ place, caption, tilt, big }: { place: string; caption: string; tilt: number; big?: boolean }) {
  const photo = usePhoto(place);
  if (!photo && !big) return null; // the cover keeps its first frame; elsewhere an empty frame would only be a gap
  return (
    <figure className={`n-polaroid${big ? " n-big" : ""}`} style={{ transform: `rotate(${tilt}deg)` }}>
      {/* eslint-disable-next-line @next/next/no-img-element -- already resized by Wikimedia */}
      {photo ? <img src={photo.src} alt={photo.title} decoding="async" /> : <div className="n-nophoto" aria-hidden>✎</div>}
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

function PhotoCredit({ place }: { place: string }) {
  const photo = usePhoto(place);
  return photo ? <span>{short(place)}: <Credit photo={photo} prefix="" />. </span> : null;
}

function Sticky({ title, items, tone }: { title: string; items: string[]; tone: "yellow" | "blue" | "green" }) {
  return <aside className={`n-sticky n-${tone}`}><h3>{title}</h3><ul>{items.map((x) => <li key={x}>{x}</li>)}</ul></aside>;
}

function RouteSketch({ origin, plan }: { origin?: { name: string; lat: number; lon: number }; plan: TripPlan }) {
  const stops = plan.stops ?? [];
  const pts = sketch([...(origin ? [origin] : []), ...stops], 520, 260);
  if (pts.length < 2) return null;
  return (
    <svg className="n-route" viewBox="0 0 520 260" role="img" aria-label={`Route: ${pts.map((p) => p.name).join(", ")}`}>
      <path className="n-line" d={scribble(pts)} />
      {pts.map((p, i) => <circle key={i} cx={p.x} cy={p.y} r={i === 0 ? 7 : 5} className={i === 0 && origin ? "n-home" : ""} />)}
      {labels(pts).map((p, i) => <text key={i} x={p.x + 12} y={p.y + 6}>{i === 0 && origin ? `${p.name} (home)` : p.name}</text>)}
    </svg>
  );
}

/** With ?print=1, opens the print dialog once the handwriting font and the photos have loaded. */
function useReadyToPrint(print: boolean) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let off = false;
    const loaded = () => [...document.images].every((i) => i.complete);
    const start = Date.now();
    const tick = async () => {
      await document.fonts.ready;
      // Photos are looked up after the page shows: wait until some have arrived and all have loaded, at most 8 s.
      const waited = Date.now() - start;
      if (off) return;
      if ((document.images.length > 0 && loaded() && waited > 1200) || waited > 8000) {
        setReady(true);
        if (print) window.print();
        return;
      }
      setTimeout(tick, 300);
    };
    void tick();
    return () => { off = true; };
  }, [print]);
  return ready;
}
