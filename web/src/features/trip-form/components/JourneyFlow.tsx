"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ApiError } from "@/shared/api/client";
import { niceDate } from "@/shared/lib/format";
import { rememberTrip } from "@/shared/lib/myTrips";
import { PHOTOS } from "@/shared/lib/photoCredits";
import { dnaPayload, loadDna, rememberRequest } from "@/shared/lib/travelerDna";
import { useSessionState } from "@/shared/lib/useSessionState";
import { Icon } from "@/shared/ui/Icon";
import { Credit } from "@/shared/ui/PlacePhoto";
import { readTrip } from "../api/intakeApi";
import { createPlan, gatewaysNear, townAt, type Gateway } from "../api/tripApi";
import { answerPlace, applyReading, EMPTY_JOURNEY, problem, STYLES, toJourneyRequest, tripLength, understood, type Journey } from "../model/journey";
import { statusOf, usePlaces } from "../model/usePlaces";
import { Calendar } from "./Calendar";

const MOODS = [
  { photo: "spiti", title: "Mountain escapes", place: "Spiti, Himachal Pradesh" },
  { photo: "ridge", title: "Weekend getaways", place: "Jalori Pass, Himachal Pradesh", ask: "Shoja, Himachal Pradesh" },
  { photo: "hampi", title: "Cultural journeys", place: "Hampi, Karnataka" },
  { photo: "munnar", title: "Nature retreats", place: "Munnar, Kerala" },
  { photo: "ghnp", title: "Offbeat destinations", place: "Great Himalayan National Park", ask: "Tirthan Valley, Himachal Pradesh" },
  { photo: "baspa", title: "Road trips", place: "Baspa Valley, Kinnaur", ask: "Sangla and Chitkul, Himachal Pradesh by road" },
] as const;
const WISHES = ["Quiet stays", "Scenic train journeys", "Less crowded places", "Local food", "Step-free access", "Photography spots"];
interface Unknown { field: "origin" | "stop"; place: string; suggestions: string[] }

/** The landing page: five calm steps from "where to?" to a planned journey. */
export function JourneyFlow() {
  const router = useRouter();
  const [j, setJ, ready] = useSessionState<Journey>("trip-journey", EMPTY_JOURNEY, (v) => ({ ...EMPTY_JOURNEY, ...v }));
  const [reading, setReading] = useState(false), [unread, setUnread] = useState(false), [creating, setCreating] = useState(false), [error, setError] = useState<string | null>(null), [unknown, setUnknown] = useState<Unknown[]>([]);
  const [hubs, setHubs] = useState<Gateway[]>([]), [blank, setBlank] = useState(false), [locating, setLocating] = useState<"" | "busy" | string>("");
  const pending = useRef<Promise<unknown>>(Promise.resolve()), latest = useRef(j), first = useRef<HTMLInputElement>(null), top = useRef<HTMLDivElement>(null);
  latest.current = j;
  const set = (p: Partial<Journey>) => setJ((s) => ({ ...s, ...p }));
  const go = (step: number) => { setError(null); set({ step }); top.current?.scrollIntoView({ block: "start" }); };

  // Start from the home city this browser remembers.
  useEffect(() => { if (ready && !latest.current.origin) { const home = loadDna().homeCity; if (home) setJ((s) => (s.origin ? s : { ...s, origin: home })); } }, [ready, setJ]);

  const places = usePlaces([j.origin]), start = statusOf(places, j.origin);
  useEffect(() => {
    setHubs([]);
    if (j.step !== 1 || start?.state !== "ok") return;
    let off = false;
    gatewaysNear(j.origin).then((g) => !off && setHubs(g)).catch(() => { /* a hint only */ });
    return () => {
      off = true;
    };
  }, [j.step, j.origin, start?.state]);

  /** Understand the first answer in the background while the traveller moves on. */
  function read(words: string) {
    const said = words.trim();
    if (!said || said === latest.current.readWords) return;
    setReading(true);
    setUnread(false);
    pending.current = readTrip([{ role: "user", content: said }], null)
      .then((r) => setJ((s) => (s.words.trim() === said ? applyReading(s, r.request, said, r.brief ?? null, r.questions, loadDna().homeCity ?? "") : s)))
      .catch(() => setUnread(true))
      .finally(() => setReading(false));
  }

  async function create() {
    setCreating(true);
    setError(null);
    setUnknown([]);
    read(latest.current.words); // only if it isn't read yet, e.g. the first try failed
    await pending.current;
    await new Promise((r) => setTimeout(r, 0)); // let the reading above land in `latest`
    const now = latest.current, missing = problem(now) ?? (now.readWords === now.words.trim() ? null : "We couldn’t read your trip just now, so we haven’t started: we’d only be guessing. Please try again in a minute.");
    if (missing) { setCreating(false); return setError(missing); }
    try {
      const dna = dnaPayload(), req = { ...toJourneyRequest(now), ...(dna ? { traveler_dna: dna } : {}) };
      const { slug } = await createPlan(req);
      rememberTrip(slug, req);
      rememberRequest(req);
      setJ({ ...EMPTY_JOURNEY, origin: now.origin }); // "Discover" starts a new journey next time
      router.push(`/p/${slug}/atlas`);
    } catch (e) {
      setUnknown((e instanceof ApiError && (e.data?.unknown as Unknown[] | undefined)) || []);
      setError((e as Error).message);
      setCreating(false);
    }
  }

  function fix(u: Unknown, label: string) {
    if (u.field === "origin") set({ origin: label });
    else setJ((s) => ({ ...s, draft: s.draft && { ...s.draft, stops: s.draft.stops?.map((x) => (x.place === u.place ? { ...x, place: label } : x)) } }));
    const left = unknown.filter((x) => x !== u);
    setUnknown(left);
    if (!left.length) setError(null);
  }

  function locate() {
    if (!navigator.geolocation) return setLocating("This browser can’t share a location. Type your city instead.");
    setLocating("busy");
    navigator.geolocation.getCurrentPosition(
      (p) => townAt(p.coords.latitude, p.coords.longitude).then((t) => { set({ origin: `${t.name}, ${t.state}` }); setLocating(""); }).catch((e) => setLocating((e as Error).message)),
      () => setLocating("We couldn’t get your location. Type your city instead."), { timeout: 9000, maximumAge: 600_000 });
  }

  const days = tripLength(j), known = understood(j), said = (k: string) => known.find((u) => u.key === k)?.text ?? "", when = [said("days"), said("month").replace(/^In/, "in")].filter(Boolean).join(" "), winter = j.from && [12, 1, 2].includes(Number(j.from.slice(5, 7))), rains = j.from && [6, 7, 8, 9].includes(Number(j.from.slice(5, 7)));
  const isRead = j.readWords !== "" && j.readWords === j.words.trim();
  const heard = (reading || unread || isRead) && (
    <section className="a-card a-glass a-heard" aria-label="What we understood" aria-live="polite">
      {reading ? <p className="a-sm a-mut"><span className="a-spin" />Reading your trip…</p> : unread && !isRead ? (
        <div className="a-hit"><span className="a-sm">We couldn’t read your trip just now.</span><button type="button" className="a-chip" onClick={() => read(j.words)}>Try again</button></div>
      ) : isRead && (
        <>
          <div className="a-h">Here’s what we understood</div>
          <div className="a-hit">{known.map((u) => (
            <button key={u.key} type="button" className={`a-chip${u.tone === "avoid" ? " was" : ""}`} aria-label={`Remove: ${u.text}`} onClick={() => setJ(u.without)}>{u.text} <Icon name="close" size={12} /></button>
          ))}{!known.length && <span className="a-sm a-mut">No place or limits named, so we’ll suggest where to go.</span>}</div>
          {j.asks.map((q) => (
            <div key={q.text} className="a-hit"><span className="a-sm">{q.text}</span>{q.options.map((o) => <button key={o} type="button" className="a-chip" onClick={() => setJ((s) => answerPlace(s, q, o))}>{o}</button>)}</div>
          ))}
          <p className="a-sm a-fnt">Not right? Remove it here, or <button type="button" className="a-link" onClick={() => go(0)}>say it differently</button>.</p>
        </>
      )}
    </section>
  );
  const nav = (ok = true, next?: React.ReactNode) => (
    <div className="a-nav2">
      <button type="button" className="a-btn" onClick={() => go(j.step - 1)} disabled={creating}>Back</button>
      {next ?? <button type="button" className="a-btn pri" disabled={!ok} onClick={() => go(j.step + 1)}>Continue</button>}
    </div>
  );

  const steps = [
    <>
      <h1>Your next journey starts somewhere.</h1>
      <p>Tell us where you want to go. We’ll figure out the best way to get there.</p>
      <form className="a-bar a-glass" onSubmit={(e) => { e.preventDefault(); if (!j.words.trim()) { setBlank(true); first.current?.focus(); return; } read(j.words); go(1); }}>
        <input ref={first} value={j.words} onChange={(e) => { setBlank(false); set({ words: e.target.value }); }} aria-label="Where do you want to go?" placeholder="Cedar valleys in January" aria-describedby={blank ? "blank-hint" : undefined} maxLength={1500} />
        <button className="a-btn pri">Start planning</button>
      </form>
      {blank && <p id="blank-hint" className="a-err" role="alert" style={{ marginTop: 10 }}>Type a place or the kind of trip you want, or pick a mood below.</p>}
      <p className="a-sm" style={{ marginTop: 18, marginBottom: 0 }}>English, Hindi or Hinglish. Or <Link href="/plan">build it stop by stop</Link>.</p>
    </>,
    <>
      <h2>Where are you starting from?</h2>
      <p>Your home city, however small.</p>
      {heard}
      <form className="a-bar a-glass" onSubmit={(e) => { e.preventDefault(); if (j.origin.trim()) go(2); }}>
        <input value={j.origin} onChange={(e) => { setLocating(""); set({ origin: e.target.value }); }} aria-label="Starting city" placeholder="Your city" autoComplete="address-level2" aria-invalid={start?.state === "missing" || undefined} />
        <button type="button" className="a-btn" onClick={locate} disabled={locating === "busy"}><Icon name="pin" /> {locating === "busy" ? "Finding you…" : "Use my location"}</button>
      </form>
      {locating && locating !== "busy" && <p className="a-err" role="alert" style={{ marginTop: 10 }}>{locating}</p>}
      {start?.state === "missing" && (
        <div className="a-hit" style={{ justifyContent: "center" }} role="status">
          <span className="a-sm a-mut">We couldn’t find that place.{start.suggestions.length ? " Did you mean" : " Try the nearest town."}</span>
          {start.suggestions.map((s) => <button key={s} type="button" className="a-chip" onClick={() => set({ origin: s })}>{s}</button>)}
        </div>
      )}
      {hubs.length > 0 && start?.state === "ok" && (
        <div className="a-card a-okc" style={{ textAlign: "left" }}>
          <div className="a-h"><Icon name="gate" /> Starting from {start.place.name}?</div>
          <p>{hubs.map((h) => `${h.city}, about ${h.km} km away`).join(", or ")}, may have faster connections for a long trip. We’ll compare them for you.</p>
        </div>
      )}
      {nav(Boolean(j.origin.trim()))}
    </>,
    <>
      <h2>When would you like to go?</h2>
      <p>{when ? `You mentioned ${when}. Pick your first and last day.` : "Pick your first and last day."}</p>
      <Calendar key={j.brief?.month ?? 0} from={j.from} to={j.to} month={j.brief?.month} onChange={(from, to) => set({ from, to })} />
      <p className="a-num" style={{ marginTop: 12, fontWeight: 600 }} aria-live="polite">
        {days ? `${niceDate(j.from)} – ${niceDate(j.to)} · ${days} day${days > 1 ? "s" : ""}` : j.from ? `${niceDate(j.from)} – now pick your last day` : "No dates yet"}
      </p>
      {days > 30 && <p className="a-err" role="alert">Trips can be up to 30 days.</p>}
      {winter && <div className="a-card a-ice" style={{ textAlign: "left" }}><div className="a-h"><Icon name="snow" /> Winter</div><p>The hills get snow and high treks close, while the plains, deserts and coasts are at their best.</p></div>}
      {rains && <div className="a-card a-ice" style={{ textAlign: "left" }}><div className="a-h"><Icon name="alert" /> Monsoon</div><p>Expect heavy rain on the coast and in the hills. Ladakh and Spiti stay mostly dry.</p></div>}
      {nav(days > 0 && days <= 30)}
    </>,
    <>
      <h2>Who’s coming, and how do you like to travel?</h2>
      <p />
      <div className="a-cnt">
        {([["Adults", "adults", 1], ["Children", "kids", 0]] as const).map(([label, k, min]) => (
          <div key={k} className="a-glass"><b>{label}</b><span>
            <button type="button" aria-label={`Fewer ${label.toLowerCase()}`} disabled={j[k] <= min} onClick={() => set({ [k]: j[k] - 1 })}>−</button>
            <output className="a-num">{j[k]}</output>
            <button type="button" aria-label={`More ${label.toLowerCase()}`} disabled={j.adults + j.kids >= 20} onClick={() => set({ [k]: j[k] + 1 })}>+</button>
          </span></div>
        ))}
      </div>
      <div className="a-styles">
        {STYLES.map((s) => <button key={s.key} type="button" className={j.style === s.key ? "on" : ""} aria-pressed={j.style === s.key} onClick={() => set({ style: s.key })}><b>{s.key}{j.style === s.key && <span>✓</span>}</b><p>{s.text}</p></button>)}
      </div>
      <label className="a-budget a-glass"><b>Budget for everyone</b><span className="a-sm a-fnt">optional</span><input inputMode="numeric" value={j.budget ? `₹${Number(j.budget).toLocaleString("en-IN")}` : ""} placeholder="₹40,000" onChange={(e) => set({ budget: e.target.value.replace(/\D/g, "").slice(0, 8) })} /></label>
      {nav()}
    </>,
    <>
      <h2>Anything that would make it special?</h2>
      <p>Food, quiet, views, access needs, places to avoid. Say it your way.</p>
      {heard}
      <textarea className="a-glass" aria-label="Special wishes" placeholder="Tell us what would make this trip special…" value={j.wishes} maxLength={600} onChange={(e) => set({ wishes: e.target.value })} />
      <div className="a-row a-ctr" style={{ marginTop: 14 }}>
        {WISHES.filter((w) => !j.wishes.toLowerCase().includes(w.toLowerCase())).map((w) => <button key={w} type="button" className="a-chip" onClick={() => set({ wishes: j.wishes.trim() ? `${j.wishes.trim()}, ${w.toLowerCase()}` : w })}>+ {w}</button>)}
      </div>
      {error && <p className="a-err" role="alert" style={{ marginTop: 16 }}>{error}</p>}
      {unknown.map((u) => (
        <div key={u.field + u.place} className="a-hit" style={{ justifyContent: "center" }}>
          <span className="a-sm a-mut">{u.suggestions.length ? <>For <b>{u.place}</b>, did you mean</> : <>Nothing matches <b>{u.place}</b>. Try the nearest town.</>}</span>
          {u.suggestions.map((s) => <button key={s} type="button" className="a-chip" onClick={() => fix(u, s)}>{s}</button>)}
        </div>
      ))}
      {nav(true, <button type="button" className="a-btn pri" disabled={creating} onClick={create}>{creating ? <><span className="a-spin" />Starting…</> : "Create my journey →"}</button>)}
    </>,
  ];

  return (
    <div className="a-root">
      <div className="a-hero" ref={top}>
        <div className="a-ph" style={{ backgroundImage: `url(${PHOTOS.hero.src})` }} />
        <div className="a-ob">
          <div className="a-prog">{steps.map((_, i) => <button key={i} type="button" className={i === j.step ? "on" : i < j.step ? "done" : ""} aria-label={`Step ${i + 1} of 5`} aria-current={i === j.step ? "step" : undefined} disabled={i > j.step || creating} onClick={() => go(i)} />)}</div>
          <div className="a-step a-page" key={j.step}>{steps[j.step] ?? steps[0]}</div>
        </div>
        <span className="a-credit"><Credit photo={PHOTOS.hero} /></span>
      </div>
      <div className="a-wrap" style={{ paddingTop: 20 }}>
        <div className="a-sec"><h2>Find a mood</h2></div>
        <div className="a-moods">
          {MOODS.map((m) => (
            <button key={m.title} type="button" className="a-mood" onClick={() => { setJ((s) => ({ ...s, words: "ask" in m ? m.ask : m.place, step: 0 })); top.current?.scrollIntoView({ behavior: "smooth" }); setTimeout(() => first.current?.focus({ preventScroll: true }), 450); }}>
              {/* eslint-disable-next-line @next/next/no-img-element -- static, already sized */}
              <img src={PHOTOS[m.photo].src} alt={PHOTOS[m.photo].title} loading="lazy" />
              <span><b>{m.title}</b><small>{m.place}</small></span>
            </button>
          ))}
        </div>
        <p className="a-sm a-fnt" style={{ marginTop: 18 }}>Photos: {MOODS.map((m, i) => <span key={m.photo}>{i > 0 && " · "}<Credit photo={PHOTOS[m.photo]} prefix="" /></span>)}</p>
      </div>
    </div>
  );
}
