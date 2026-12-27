"use client";

import { typical } from "@/shared/lib/format";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { apiGet } from "@/shared/api/client";
import { usePlan } from "@/shared/api/usePlan";
import { useActiveSlug } from "@/shared/lib/activePlan";
import { ensureTrip } from "@/shared/lib/myTrips";
import { CONTROLS_ID } from "@/shared/ui/AppShell";
import { Icon } from "@/shared/ui/Icon";
import { Shaping } from "@/shared/ui/Shaping";
import { useTheme } from "@/shared/ui/theme";
import { tripNodes, type AtlasData, type TripNode } from "../model/nodes";
import { pointHeights } from "../model/terrain";
import type { Atlas, Placed } from "../scene/createAtlas";
import { Dock } from "./Dock";
import { Panel } from "./Panel";

const EMPTY: AtlasData = { origin: null, segments: [], complete: true };
const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const isPhone = () => window.innerWidth <= 700;

export function AtlasView({ slug: initial }: { slug: string }) {
  const slug = useActiveSlug(initial);
  const { record, events, error } = usePlan(slug);
  if (error) return <div className="a-root a-wrap"><header><h1>Couldn’t load this trip</h1><p>{error}</p></header><Link className="a-btn pri" href="/">Plan a new trip</Link></div>;
  if (!record) return <div className="a-root a-atlas"><div className="a-load"><span><span className="a-spin" />Opening the atlas…</span></div></div>;
  if (!record.plan) return <div className="a-root"><Shaping slug={slug} record={record} events={events} /></div>;
  return <TripAtlas slug={record.slug} plan={record.plan} />;
}

function TripAtlas({ slug, plan }: { slug: string; plan: NonNullable<ReturnType<typeof usePlan>["record"]>["plan"] & object }) {
  const theme = useTheme();
  const canvas = useRef<HTMLCanvasElement>(null), panel = useRef<HTMLDivElement>(null), dock = useRef<HTMLDivElement>(null), caps = useRef<HTMLDivElement>(null), lines = useRef<SVGSVGElement>(null);
  const atlas = useRef<Atlas | null>(null), timer = useRef<ReturnType<typeof setTimeout> | null>(null), sizes = useRef(new Map<string, [number, number]>());
  const [data, setData] = useState<{ slug: string; data: AtlasData } | null>(null);
  const [sceneReady, setSceneReady] = useState(false);
  const [drawn, setDrawn] = useState(false); // terrain on screen
  const [trouble, setTrouble] = useState<"no3d" | "tiles" | null>(null);
  const [veil, setVeil] = useState(false);
  const [selected, setSelected] = useState("overview");
  const [touring, setTouring] = useState(false);
  const [folded, setFolded] = useState(false);
  const [heights, setHeights] = useState<Record<string, number>>({});
  const [controls, setControls] = useState<HTMLElement | null>(null);

  const ready = data?.slug === slug ? data.data : null;
  const nodes = useMemo(() => tripNodes(plan, ready ?? EMPTY), [plan, ready]);
  const live = useRef({ nodes, selected });
  live.current = { nodes, selected };

  useEffect(() => setControls(document.getElementById(CONTROLS_ID)), []);
  useEffect(() => {
    const c = plan.total_cost;
    ensureTrip(slug, plan.request, { place: plan.stops[0]?.name, stops: plan.stops.length, days: plan.days.length, cost: c ? typical(c) : null });
  }, [slug, plan]);
  useEffect(() => {
    let off = false;
    apiGet<AtlasData>(`/api/plans/${slug}/atlas`).then((d) => !off && setData({ slug, data: d })).catch(() => !off && setData({ slug, data: EMPTY }));
    return () => {
      off = true;
    };
  }, [slug]);

  // ---------------------------------------------------------------- how much of the screen the panels cover
  const measure = useCallback(() => {
    sizes.current.clear();
    const p = panel.current, d = dock.current;
    if (!p || !d || d.querySelector(".a-chips")) return; // suggestions open for a moment: don't move the map under them
    const bottom = window.innerHeight - d.getBoundingClientRect().top + 10;
    atlas.current?.setFree(isPhone() ? { left: 0, right: 0, top: 70, bottom } : { left: p.classList.contains("a-tucked") ? 0 : p.offsetWidth + 34, right: 60, top: 76, bottom });
  }, []);

  // ---------------------------------------------------------------- floating labels, kept apart from each other
  const place = useCallback((all: Placed[], world: string) => {
    const root = caps.current, svg = lines.current;
    if (!root || !svg) return;
    const { nodes: list, selected: sel } = live.current, W = window.innerWidth, kind = new Map(list.map((n) => [n.id, n.kind]));
    const p = panel.current, left = isPhone() || !p || p.classList.contains("a-tucked") ? 10 : p.offsetWidth + 34, floor = dock.current?.getBoundingClientRect().top ?? window.innerHeight;
    let items = all.filter((m) => m.visible);
    if (world === "route") { // stops in one valley share a label on the wide map
      const groups: Placed[][] = [];
      for (const m of items.filter((x) => kind.get(x.id) === "stop")) { const g = groups.find((q) => q.some((o) => Math.hypot(o.x - m.x, o.y - m.y) < 46)); if (g) g.push(m); else groups.push([m]); }
      items = items.filter((m) => !groups.some((g) => g.length > 1 && g.includes(m) && m !== g[0]));
      for (const el of root.querySelectorAll<HTMLElement>("[data-cap]")) { const g = groups.find((q) => q[0].id === el.dataset.cap), text = g && g.length > 1 ? g.map((m) => list.find((n) => n.id === m.id)?.name).join(" · ") : null; setLabel(el, text, sizes.current); }
    } else for (const el of root.querySelectorAll<HTMLElement>("[data-cap]")) setLabel(el, null, sizes.current);
    items.sort((a, b) => Number(b.id === sel) - Number(a.id === sel) || a.y - b.y);
    const taken: [number, number, number, number][] = [], shown = new Set<string>();
    for (const m of items) {
      const el = root.querySelector<HTMLElement>(`[data-cap="${m.id}"]`), ln = svg.querySelector<SVGLineElement>(`[data-line="${m.id}"]`);
      if (!el || !ln || m.x < left - 10 || m.y < 62 || m.y > floor) continue;
      let size = sizes.current.get(m.id);
      if (!size) sizes.current.set(m.id, (size = [el.offsetWidth, el.offsetHeight]));
      const [w, h] = size;
      for (const [dx, dy] of [[16, -46], [16, 14], [-w - 16, -46], [-w - 16, 14], [16, -90], [-w - 16, -90], [16, 58]]) {
        const x = Math.min(Math.max(m.x + dx, left), W - w - 12), y = Math.max(m.y + dy, 76);
        if (y + h > floor - 4 || taken.some(([a, b, c, d]) => x < a + c + 6 && x + w + 6 > a && y < b + d + 6 && y + h + 6 > b)) continue;
        taken.push([x, y, w, h]);
        shown.add(m.id);
        el.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
        el.style.visibility = "visible";
        const ends = { x1: m.x, y1: m.y, x2: Math.min(Math.max(m.x, x + 8), x + w - 8), y2: y > m.y ? y : y + h };
        for (const [k, v] of Object.entries(ends)) ln.setAttribute(k, v.toFixed(1));
        ln.style.display = "";
        break;
      }
    }
    root.querySelectorAll<HTMLElement>("[data-cap]").forEach((e) => { if (!shown.has(e.dataset.cap!)) e.style.visibility = "hidden"; });
    svg.querySelectorAll<SVGLineElement>("[data-line]").forEach((e) => { if (!shown.has(e.dataset.line!)) e.style.display = "none"; });
  }, []);

  // ---------------------------------------------------------------- the scene (three.js loads only here)
  const stopTour = useCallback(() => { if (timer.current) clearTimeout(timer.current); timer.current = null; setTouring(false); }, []);
  useEffect(() => {
    let off = false;
    import("../scene/createAtlas").then(({ createAtlas }) => {
      if (off || !canvas.current) return;
      atlas.current = createAtlas(canvas.current, { theme: document.documentElement.dataset.theme === "light" ? "light" : "dark", reduced: reducedMotion(), onGrab: stopTour, onVeil: setVeil, onFrame: place });
      atlas.current.start();
      setSceneReady(true);
    }).catch((e) => { console.warn("3D unavailable:", (e as Error).message); if (!off) setTrouble("no3d"); });
    const seen = () => (document.hidden ? atlas.current?.stop() : atlas.current?.start());
    window.addEventListener("resize", measure);
    document.addEventListener("visibilitychange", seen);
    return () => {
      off = true;
      window.removeEventListener("resize", measure);
      document.removeEventListener("visibilitychange", seen);
      if (timer.current) clearTimeout(timer.current);
      atlas.current?.dispose();
      atlas.current = null;
    };
  }, [measure, place, stopTour]);

  useEffect(() => {
    const a = atlas.current;
    if (!sceneReady || !a || !ready) return;
    let off = false;
    setSelected("overview");
    measure();
    const month = Number(plan.request.start_date?.slice(5, 7)) || plan.stops[0]?.season?.month || new Date().getMonth() + 1;
    a.setPlan(nodes, ready.segments, month).then(() => {
      if (off) return;
      setTrouble(null);
      setDrawn(true);
      a.drawRoute();
    }).catch(() => !off && setTrouble("tiles"));
    return () => {
      off = true;
    };
  }, [sceneReady, ready, nodes, plan, measure]);

  useEffect(() => {
    let off = false;
    const placed = nodes.filter((n) => n.at);
    setHeights({});
    void pointHeights(placed.map((n) => n.at!)).then((hs) => { if (!off) { sizes.current.clear(); setHeights(Object.fromEntries(hs.flatMap((h, i) => (h == null ? [] : [[placed[i].id, h]])))); } });
    return () => {
      off = true;
    };
  }, [nodes]);

  useEffect(() => { atlas.current?.setTheme(theme); }, [theme, sceneReady]);
  useEffect(() => { const t = setTimeout(measure, 380); return () => clearTimeout(t); }, [folded, measure]);
  useEffect(() => {
    if (!dock.current) return;
    const ro = new ResizeObserver(measure);
    ro.observe(dock.current);
    return () => ro.disconnect();
  }, [measure]);

  // ---------------------------------------------------------------- moving through the trip
  const go = useCallback((id: string) => { setSelected(id); void atlas.current?.go(id); }, []);
  const choose = useCallback((id: string) => { stopTour(); go(id); }, [go, stopTour]);
  function play() {
    if (touring) return stopTour();
    setTouring(true);
    const list = live.current.nodes;
    let i = list.findIndex((n) => n.id === selected);
    if (i >= list.length - 1) i = 0;
    if (i === 0) { go("overview"); atlas.current?.drawRoute(); }
    const next = () => {
      i++;
      if (i >= list.length) { stopTour(); go("overview"); return; }
      go(list[i].id);
      timer.current = setTimeout(next, 4600);
    };
    timer.current = setTimeout(next, i === 0 ? 3900 : 300);
  }

  const index = Math.max(0, nodes.findIndex((n) => n.id === selected)), node = nodes[index];
  const line = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = line.current?.querySelector<HTMLElement>(".on"), box = line.current;
    if (el && box) box.scrollTo({ left: el.offsetLeft - box.clientWidth / 2 + el.offsetWidth / 2, behavior: reducedMotion() ? "auto" : "smooth" });
  }, [selected]);

  return (
    <section className={`a-root a-atlas${folded ? " folded" : ""}`} aria-label="3D atlas">
      <h1 className="sr-only">{nodes[1]?.name} to {plan.stops.at(-1)?.name.split(",")[0]}: 3D atlas</h1>
      <canvas ref={canvas} className="a-gl" tabIndex={0} aria-label="3D terrain map of the route. Use the timeline below to move between places." />
      <div className={`a-veil${veil ? " on" : ""}`} />
      {trouble === "no3d" && <div className="a-nogl" style={{ display: "grid" }}><div><h2>3D isn’t available in this browser</h2><p className="a-mut">Everything else works. Use the timeline to move through the trip, or open the <Link href={`/p/${slug}`}>itinerary</Link>.</p></div></div>}
      {trouble === "tiles" && <div className="a-nogl" style={{ display: "grid" }}><div><h2>The terrain didn’t load</h2><p className="a-mut">Check your connection, then try again.</p><button type="button" className="a-btn" style={{ marginTop: 14 }} onClick={() => window.location.reload()}>Try again</button></div></div>}
      {!drawn && !trouble && <div className="a-load"><span role="status"><span className="a-spin" />Drawing the terrain…</span></div>}
      <svg ref={lines} className="a-lines" aria-hidden>{nodes.map((n) => n.at && <line key={n.id} data-line={n.id} style={{ display: "none" }} />)}</svg>
      <div ref={caps}>
        {nodes.map((n) => n.at && n.kind !== "home" && (
          <button key={n.id} type="button" data-cap={n.id} tabIndex={-1} onClick={() => choose(n.id)}
                  className={`a-cap a-glass${n.kind === "gateway" ? " gw" : ""}${n.id === selected ? " on" : ""}`}>
            <i>{n.no}</i><span data-text={n.name}>{n.name}</span>{heights[n.id] != null && <small className="a-num">{heights[n.id].toLocaleString("en-IN")} m</small>}
          </button>
        ))}
      </div>

      <Panel ref={panel} slug={slug} plan={plan} node={node} nodes={nodes} heights={heights} folded={folded}
             onStep={(d) => choose(nodes[Math.min(Math.max(index + d, 0), nodes.length - 1)].id)} first={index === 0} last={index === nodes.length - 1} />
      <button type="button" className="a-fold a-glass" aria-label={folded ? "Show trip panel" : "Hide trip panel"} aria-expanded={!folded} onClick={() => setFolded(!folded)} style={folded ? { scale: "-1 1" } : undefined}><Icon name="left" /></button>

      <div ref={dock} className="a-dock">
        <div ref={line} className="a-line a-glass" role="group" aria-label="Trip timeline">
          {nodes.map((n, i) => <TimelineStop key={n.id} node={n} state={i === index ? "on" : i < index ? "was" : ""} first={i === 0} onClick={() => choose(n.id)} />)}
        </div>
        <Dock slug={slug} plan={plan} touring={touring} />
      </div>

      <div className="a-side a-glass">
        <button type="button" aria-label="Zoom in" onClick={() => atlas.current?.zoom(0.8)}><Icon name="plus" /></button>
        <button type="button" aria-label="Zoom out" onClick={() => atlas.current?.zoom(1.25)}><Icon name="minus" /></button>
      </div>
      <div className="a-legend a-glass"><span><u />Train</span><span><u className="a-rd" />Road</span><span><u className="a-fl2" />Flight</span></div>

      {controls && createPortal(
        <>
          <button type="button" className="a-play" onClick={play} disabled={!drawn} aria-label={touring ? "Pause tour" : "Play 3D tour"}><Icon name={touring ? "pause" : "play"} /><span className="a-t">{touring ? "Pause tour" : "Play 3D tour"}</span></button>
          <button type="button" onClick={() => choose("overview")} aria-label="Reset view"><Icon name="reset" /><span className="a-t">Reset view</span></button>
        </>, controls)}
    </section>
  );
}

/** On the wide map a label may speak for a whole valley: "Jibhi · Shoja · Tirthan Valley". */
function setLabel(el: HTMLElement, group: string | null, sizes: Map<string, [number, number]>) {
  const span = el.querySelector<HTMLElement>("[data-text]"), small = el.querySelector<HTMLElement>("small");
  if (!span) return;
  const text = group ?? span.dataset.text!;
  if (span.textContent === text) return;
  span.textContent = text;
  if (small) small.style.display = group ? "none" : "";
  sizes.delete(el.dataset.cap!);
}

function TimelineStop({ node, state, first, onClick }: { node: TripNode; state: string; first: boolean; onClick: () => void }) {
  return (
    <>
      {!first && <hr aria-hidden />}
      <button type="button" className={state} aria-current={state === "on" ? "step" : undefined} onClick={onClick}>
        <i>{first ? <Icon name="peak" size={13} /> : state === "was" ? "✓" : Number(node.no)}</i>{node.kind === "home" ? "Home" : node.name}
      </button>
    </>
  );
}
