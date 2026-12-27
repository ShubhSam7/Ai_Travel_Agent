"use client";

import Link from "next/link";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";

import type { TripPlan } from "@/shared/api/types";
import { blockedReason } from "@/shared/lib/blocked";
import { overBudget } from "@/shared/budget/budget";
import { inr, MONTHS, niceDate, typical } from "@/shared/lib/format";
import { BlockedNotice } from "@/shared/ui/BlockedNotice";
import { Ideas } from "@/shared/ui/Ideas";
import { Icon } from "@/shared/ui/Icon";
import { MODE_NAME, RideCard } from "@/shared/ui/RideCard";
import { StayCard } from "@/shared/ui/StayCard";
import { lead, pick, type TripNode } from "../model/nodes";

const short = (n: string) => n.split(",")[0];
const minutes = (legs: { duration_min?: number | null }[]) => legs.reduce((s, l) => s + (l.duration_min ?? 0), 0);


interface Props {
  slug: string; plan: TripPlan; node: TripNode; nodes: TripNode[]; heights: Record<string, number>; folded: boolean; first: boolean; last: boolean; onStep: (d: number) => void;
}

/** The travel guide over the map: the whole trip, or the place that's selected. A bottom sheet on phones. */
export const Panel = forwardRef<HTMLDivElement, Props>(function Panel({ slug, plan, node, nodes, heights, folded, first, last, onStep }, ref) {
  const root = useRef<HTMLDivElement>(null), scroll = useRef<HTMLDivElement>(null), drag = useRef<{ y: number; moved: number } | null>(null);
  useImperativeHandle(ref, () => root.current!);
  const [up, setUp] = useState(false), [perHead, setPerHead] = useState(false);
  useEffect(() => { scroll.current?.scrollTo(0, 0); }, [node.id]);

  const people = plan.request.travelers, cost = plan.total_cost, mid = cost ? typical(cost) : null, over = overBudget(plan);
  const trip = { slug, title: [plan.request.origin, ...plan.stops.map((s) => s.name)].map(short).join(" → ") };

  const peek = () => (root.current?.offsetHeight ?? 0) - 236;
  const grab = {
    onPointerDown: (e: React.PointerEvent<HTMLButtonElement>) => { drag.current = { y: e.clientY, moved: 0 }; e.currentTarget.setPointerCapture(e.pointerId); root.current?.classList.add("drag"); },
    onPointerMove: (e: React.PointerEvent) => { if (!drag.current) return; drag.current.moved = e.clientY - drag.current.y; root.current!.style.transform = `translateY(${Math.min(Math.max((up ? 0 : peek()) + drag.current.moved, 0), peek())}px)`; },
    onPointerUp: () => { const m = drag.current?.moved ?? 0; release(); if (Math.abs(m) >= 6) setUp(m < -40 ? true : m > 40 ? false : up); else setUp(!up); },
    onPointerCancel: () => release(),
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setUp(!up); } },
  };
  function release() { drag.current = null; root.current?.classList.remove("drag"); root.current!.style.transform = ""; }

  return (
    <div ref={root} className={`a-panel a-glass${up ? " up" : ""}${folded ? " a-tucked" : ""}`} inert={folded || undefined}>
      <button type="button" className="a-grab" aria-label={up ? "Collapse trip details" : "Expand trip details"} aria-expanded={up} {...grab} />
      <div ref={scroll} className="a-scroll">
        {blockedReason(plan) ? <><span className="a-lab">Final check</span><h1>{trip.title}</h1><BlockedNotice plan={plan} slug={slug} /></> : node.kind === "overview" ? <Overview plan={plan} nodes={nodes} heights={heights} trip={trip} /> : node.kind === "stop" ? <Stop plan={plan} node={node} height={heights[node.id]} trip={trip} /> : <Passing plan={plan} node={node} height={heights[node.id]} />}
        <p style={{ marginTop: 18 }} className="a-sm"><Link href={`/p/${slug}`}>{blockedReason(plan) ? "See the routes we checked" : "Read the full itinerary"}</Link></p>
      </div>
      <div className="a-foot">
        <div className="a-r">
          <div>
            <strong>{mid == null || blockedReason(plan) ? "No estimate" : inr(Math.round((perHead ? mid / people : mid) / 10) * 10)}</strong>
            <span className="a-sm a-fnt">{perHead ? "per person" : `${people} traveller${people > 1 ? "s" : ""}`} · Estimated all-in</span>
            {over != null && !blockedReason(plan) && <span className={`a-sm ${over ? "a-err" : "a-mut"}`} style={{ display: "block" }}>{over ? `${inr(over)} over your ${inr(plan.request.budget_inr!)} budget` : `Within your ${inr(plan.request.budget_inr!)} budget`}</span>}
          </div>
          <div className="a-seg" role="group" aria-label="Show cost as">
            {[["Total", false], ["Per person", true]].map(([t, v]) => <button key={String(t)} type="button" className={perHead === v ? "on" : ""} aria-pressed={perHead === v} onClick={() => setPerHead(v as boolean)}>{t}</button>)}
          </div>
        </div>
        <div className="a-r">
          <button type="button" className="a-btn s" disabled={first} onClick={() => onStep(-1)}>Previous stop</button>
          <button type="button" className="a-btn s" disabled={last} onClick={() => onStep(1)}>Next stop</button>
        </div>
      </div>
    </div>
  );
});

const metres = (n: number | undefined) => (n == null ? null : `${n.toLocaleString("en-IN")} m`);
type Trip = { slug: string; title: string };

function Overview({ plan, nodes, heights, trip }: { plan: TripPlan; nodes: TripNode[]; heights: Record<string, number>; trip: Trip }) {
  const stops = plan.stops, high = Math.max(...nodes.filter((n) => n.kind === "stop").map((n) => heights[n.id] ?? -1)), from = heights[nodes[1]?.id];
  const date = plan.request.start_date, first = pick(plan.legs[0]), chosenVia = plan.legs.map(pick).find((o) => o?.via && o.note);
  const other = plan.legs.flatMap((l) => l.options.filter((o) => o.via && o.note && (o.duration_min ?? minutes(o.legs)) < (pick(l)?.duration_min ?? minutes(pick(l)?.legs ?? []))))[0];
  const s = stops[0], stay = s?.stays.find((x) => x.name === s.stay_pick) ?? s?.stays[0];
  const modes = [...new Set((first?.legs ?? []).filter((l) => l.mode !== "walk").map((l) => MODE_NAME[l.mode].toLowerCase()))].join(", then ");
  return (
    <>
      <span className="a-lab">Overview · Full 3D route</span>
      <h1>{nodes[1]?.name} to {short(stops.at(-1)?.name ?? plan.destination)}</h1>
      <div className="a-meta a-num">
        {from != null && high >= 0 && <span>{metres(from)} → {metres(high)}</span>}
        <span>{plan.days.length} days</span>
        {date && <span>{MONTHS[Number(date.slice(5, 7)) - 1]} {date.slice(0, 4)}</span>}
      </div>
      <p className="a-lead">{lead(plan.ai?.overview) || `${stops.map((x) => short(x.name)).join(", ")}, in ${plan.days.length} days.`}</p>
      {(plan.ideas?.length ?? 0) > 0 && <div className="a-card a-ice"><div className="a-h"><Icon name="alert" /> Over your budget</div><Ideas ideas={plan.ideas} title="Ways to make it fit" /></div>}
      {(chosenVia || first) && (
        <div className="a-card a-okc">
          <div className="a-h"><Icon name="gate" /> {chosenVia ? `Smart routing via ${chosenVia.via}` : "How you get there"}</div>
          <p>{chosenVia?.note ?? <>{modes.charAt(0).toUpperCase() + modes.slice(1)}: about {Math.max(1, Math.round((first!.duration_min ?? minutes(first!.legs)) / 60))} h on the way out.</>}</p>
          {!chosenVia && other && <p style={{ marginTop: 8 }}>A faster option via {other.via}: {other.note}</p>}
        </div>
      )}
      {stay && <StayCard stay={stay} city={s.name} trip={trip} seed={1} />}
      {s && <HeadsUp stop={s} />}
    </>
  );
}

function HeadsUp({ stop }: { stop: TripPlan["stops"][number] }) {
  const s = stop.season, closed = stop.activities.filter((a) => !a.season_ok).slice(0, 3).map((a) => a.name);
  if (!s) return null;
  const icy = (s.avg_min_c ?? 99) <= 4, wet = (s.avg_rain_mm ?? 0) >= 200, hot = (s.avg_max_c ?? 0) >= 37;
  return (
    <div className="a-card a-ice">
      <div className="a-h"><Icon name={icy ? "snow" : "sun"} /> Before you go</div>
      <p>
        {s.avg_min_c != null && s.avg_max_c != null && <>Expect {Math.round(s.avg_min_c)}° to {Math.round(s.avg_max_c)}°C in {short(stop.name)}. </>}
        {s.reasons[0] && <>{s.reasons[0].replace(/\.$/, "")}. </>}
        {icy && "Pack thermal layers, and keep cash for mountain transport. "}{wet && "Carry rain gear and allow extra time on the road. "}{hot && "Plan mornings and evenings outdoors. "}
        {closed.length > 0 && <>Usually closed now: {closed.join(", ")}.</>}
      </p>
    </div>
  );
}

function Stop({ plan, node, height, trip }: { plan: TripPlan; node: TripNode; height?: number; trip: Trip }) {
  const s = node.stop!, stay = s.stays.find((x) => x.name === s.stay_pick) ?? s.stays[0], note = plan.ai?.day_notes.find((n) => n.day === node.days[0]?.day)?.note;
  return (
    <>
      <span className="a-lab">Stop {node.no}{s.name.includes(",") ? ` · ${s.name.split(",").slice(1).join(",").trim()}` : ""}</span>
      <h1>{node.name}</h1>
      <div className="a-meta a-num">{metres(height) && <span>{metres(height)}</span>}<span>{s.nights} night{s.nights === 1 ? "" : "s"}</span>{s.arrive && <span>{niceDate(s.arrive)}</span>}</div>
      {note && <p className="a-lead">{lead(note, 260)}</p>}
      {stay && <StayCard stay={stay} city={s.name} trip={trip} seed={node.stopIndex! + 2} />}
      <HeadsUp stop={s} />
      {node.days.length > 0 && <div className="a-card"><div className="a-h">Your days here</div>{node.days.map((d) => <p key={d.day} style={{ marginTop: 6 }}><b className="a-num" style={{ color: "var(--text)" }}>Day {d.day}</b> · {d.title}</p>)}</div>}
      <Rides title="Getting here" legs={pick(plan.legs[node.leg])?.legs ?? []} />
    </>
  );
}

function Rides({ title, legs }: { title: string; legs: TripPlan["legs"][number]["options"][number]["legs"] }) {
  if (!legs.length) return <p className="a-sm a-mut" style={{ marginTop: 16 }}>No route was found for this stretch. Try a nearby city, or check flights.</p>;
  return <><h3 style={{ margin: "22px 0 0", fontSize: 20 }}>{title}</h3>{legs.map((l, i) => <RideCard key={i} leg={l} />)}</>;
}

/** The start, a change of transport, or home again. */
function Passing({ plan, node, height }: { plan: TripPlan; node: TripNode; height?: number }) {
  const gateway = node.kind === "gateway", home = node.kind === "home", opt = pick(plan.legs[node.leg]), m = (x?: { mode: keyof typeof MODE_NAME }) => (x ? MODE_NAME[x.mode].toLowerCase() : "");
  return (
    <>
      <span className="a-lab">{gateway ? "Gateway" : home ? "Journey’s end" : "Starting point"} {node.no}</span>
      <h1>{node.name}</h1>
      <div className="a-meta a-num">{metres(height) && <span>{metres(height)}</span>}{node.days[0]?.date && <span>{niceDate(node.days[0].date)}</span>}</div>
      <p className="a-lead">{gateway ? (node.inn?.mode === node.out?.mode ? `You change ${m(node.inn)}s here. Leave time between the two.` : `You change here from ${m(node.inn)} to ${m(node.out)}. Leave time between the two.`) : home ? "Back where you started." : "Your journey starts here."}</p>
      {opt?.note && opt.via && <div className="a-card a-okc"><div className="a-h"><Icon name="gate" /> Recommended gateway</div><p>{opt.note}</p></div>}
      {gateway ? <Rides title="Your connection" legs={[node.inn, node.out].filter((l) => l !== undefined)} /> : <Rides title={home ? "The way home" : "Setting off"} legs={opt?.legs ?? []} />}
    </>
  );
}
