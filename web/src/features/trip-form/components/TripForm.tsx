"use client";

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "@/shared/api/client";
import { Chip } from "@/shared/ui/Chip";
import { Icon } from "@/shared/ui/Icon";
import { rememberTrip } from "@/shared/lib/myTrips";
import { useSessionState } from "@/shared/lib/useSessionState";
import { dnaPayload, rememberRequest } from "@/shared/lib/travelerDna";
import { createPlan, fetchPlanRequest, fetchSuggestions, type Suggestion } from "../api/tripApi";
import {
  defaultStartDate, EMPTY, filledStops, fromRequest, INTERESTS, newStop, nightsFixed, PACES, returnDate, reviveForm,
  toRequest, tripDays, validate, type FormState,
} from "../model/form";
import { applyDraft } from "../model/intake";
import { statusOf, usePlaces } from "../model/usePlaces";
import { DescribeTrip } from "./DescribeTrip";
import { BudgetField, DatesField, TravelersField } from "./Fields";
import type { PreviewPoint } from "./RoutePreview";
import { StopChain } from "./StopChain";

const RoutePreview = dynamic(() => import("./RoutePreview"), {
  ssr: false,
  loading: () => <div className="preview__map preview__map--loading">Loading map…</div>,
});

/** A place the API couldn't find when planning was asked for, with its "did you mean" suggestions. */
interface UnknownPlace {
  field: "origin" | "stop";
  index: number | null;
  place: string;
  suggestions: string[];
}

const STATE_CODES: Record<string, string> = {
  "Andhra Pradesh": "AP", "Arunachal Pradesh": "AR", Assam: "AS", Bihar: "BR", Chhattisgarh: "CG", Goa: "GA", Gujarat: "GJ",
  Haryana: "HR", "Himachal Pradesh": "HP", Jharkhand: "JH", Karnataka: "KA", Kerala: "KL", "Madhya Pradesh": "MP",
  Maharashtra: "MH", Manipur: "MN", Meghalaya: "ML", Mizoram: "MZ", Nagaland: "NL", Odisha: "OD", Punjab: "PB",
  Rajasthan: "RJ", Sikkim: "SK", "Tamil Nadu": "TN", Telangana: "TS", Tripura: "TR", "Uttar Pradesh": "UP",
  Uttarakhand: "UK", "West Bengal": "WB", "National Capital Territory of Delhi": "DL", Delhi: "DL", "Jammu and Kashmir": "JK",
  Ladakh: "LA", Puducherry: "PY", Chandigarh: "CH",
};

const km = (a: PreviewPoint, b: PreviewPoint) => {
  const r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
};

export function TripForm() {
  const router = useRouter();
  // Kept for the browser tab, so Back or "Edit and try again" returns to the same form.
  const [f, setF, ready] = useSessionState<FormState>("trip-form", EMPTY, reviveForm);
  const [error, setError] = useState<string | null>(null);
  const [unknown, setUnknown] = useState<UnknownPlace[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [altOn, setAltOn] = useSessionState("trip-alt-stops", false);
  const [alts, setAlts] = useState<Suggestion[] | null>(null);
  const [altState, setAltState] = useState<"idle" | "loading" | "error">("idle");
  const errorRef = useRef<HTMLDivElement>(null);

  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }));

  // The default date depends on the user's clock and timezone: set it after hydration (and after any
  // saved form is restored) so the server-rendered HTML and the browser's first render are identical.
  useEffect(() => {
    if (!ready) return;
    setF((s) => (s.startDate ? s : { ...s, startDate: defaultStartDate() }));
    // "/?from=<slug>": edit the trip a plan was made from (the plan page's "Edit and try again").
    const from = new URLSearchParams(window.location.search).get("from");
    if (from) {
      fetchPlanRequest(from)
        .then((req) => setF(fromRequest(req)))
        .catch(() => { /* plan gone: keep the form as it is */ })
        .finally(() => router.replace("/"));
    }
  }, [ready, setF, router]);

  // Bring a problem into view: "Build it now" sits above the form, far from the error line.
  useEffect(() => {
    if (error) errorRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [error]);

  const month = f.startDate ? Number(f.startDate.slice(5, 7)) : null;
  const days = tripDays(f);
  const fixedNights = nightsFixed(f);
  const perDay = f.budget && f.travelers && days ? Math.round(Number(f.budget) / f.travelers / days) : undefined;
  const filled = filledStops(f);

  // Live lookups for the preview map and inline "not found" on each stop.
  const places = usePlaces([f.origin, ...filled.map((s) => s.place)]);
  const originSt = statusOf(places, f.origin);
  const statuses = [originSt, ...filled.map((s) => statusOf(places, s.place))];
  const okPoints = statuses.flatMap((st, i) => (st?.state === "ok" ? [{ ...st.place, n: i + 1 }] : []));
  const pointsSig = okPoints.map((p) => `${p.n}:${p.lat},${p.lon}`).join("|");
  const points: PreviewPoint[] = useMemo(
    () => okPoints.map((p) => ({ n: p.n, label: p.name, lat: p.lat, lon: p.lon })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [pointsSig],
  );
  const routeKm = points.slice(1).reduce((sum, p, i) => sum + km(points[i], p), 0) * 1.25; // roads ≈ 1.25 × straight line
  const missing = statuses.filter((st) => st?.state === "missing").length;
  const checking = statuses.some((st) => st?.state === "checking");
  const routeStatus = !f.origin.trim() || !filled.length ? { cls: "pill--muted", text: "Add a start and a destination" }
    : missing ? { cls: "pill--bad", text: `${missing} place${missing > 1 ? "s" : ""} to fix` }
    : checking ? { cls: "pill--muted", text: "Checking places…" }
    : { cls: "pill--good", text: "Route Validated ✓" };

  function applyPlace(u: UnknownPlace, label: string) {
    if (u.field === "origin") set("origin", label);
    else setF((s) => ({ ...s, stops: s.stops.map((st) => (filledStops(s)[u.index ?? -1]?.id === st.id ? { ...st, place: label } : st)) }));
    const left = unknown.filter((x) => x !== u);
    setUnknown(left);
    if (!left.length) setError(null);
  }

  async function loadAlternatives() {
    if (!month) return;
    setAltState("loading");
    try {
      setAlts(await fetchSuggestions(month, f.interests, perDay));
      setAltState("idle");
    } catch {
      setAltState("error");
    }
  }
  useEffect(() => {
    if (altOn && ready && month) void loadAlternatives();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [altOn, ready, month, f.interests.join(",")]);

  function addStop(label: string) {
    setF((s) => {
      const empty = s.stops.find((st) => !st.place.trim());
      if (empty) return { ...s, stops: s.stops.map((st) => (st.id === empty.id ? { ...st, place: label } : st)) };
      return s.stops.length >= 8 ? s : { ...s, stops: [...s.stops, newStop(label)] };
    });
  }

  async function submit(e?: React.FormEvent) {
    e?.preventDefault();
    const problem = validate(f);
    if (problem) return setError(problem);
    setError(null);
    setUnknown([]);
    setSubmitting(true);
    try {
      const dna = dnaPayload(); // what earlier trips and chats taught us about this traveller
      const req = { ...toRequest(f), ...(dna ? { traveler_dna: dna } : {}) };
      const { slug } = await createPlan(req);
      rememberTrip(slug, req);
      rememberRequest(req);
      router.push(`/p/${slug}`);
    } catch (err) {
      const found = err instanceof ApiError ? (err.data?.unknown as UnknownPlace[] | undefined) : undefined;
      setUnknown(found ?? []);
      setError((err as Error).message);
      setSubmitting(false);
    }
  }

  const chosen = new Set(filled.map((s) => s.place.split(",")[0].trim().toLowerCase()));

  return (
    <div className="planner">
      <div className="planner__main">
        <header className="planner__intro">
          <span className="pill pill--accent">India route &amp; itinerary journal</span>
          <h1>Where to next?</h1>
          <p>Describe your trip in English, Hindi, or Hinglish, or build your route stop by stop.</p>
        </header>

        <DescribeTrip
          planning={submitting}
          onPlan={() => submit()}
          onDraft={(d, description) => setF((s) => ({ ...applyDraft(s, d), description }))}
        />

        <form className="card details" onSubmit={submit} noValidate>
          <div className="card__head"><h2>Trip Details</h2></div>

          <label className="field">
            <span className="label">Starting from</span>
            <span className={`box${originSt?.state === "missing" ? " box--bad" : ""}`}>
              <Icon name="pin" className="box__icon" />
              <input
                className="box__input"
                value={f.origin}
                onChange={(e) => set("origin", e.target.value)}
                placeholder="Your city, e.g. Pune"
                autoComplete="address-level2"
                aria-invalid={originSt?.state === "missing" || undefined}
              />
              {originSt?.state === "ok" && (
                <span className="pill pill--muted">{STATE_CODES[originSt.place.state ?? ""] ?? originSt.place.state ?? "India"}, India</span>
              )}
              {originSt?.state === "missing" && <span className="pill pill--bad">Not found</span>}
            </span>
            {originSt?.state === "missing" && originSt.suggestions.length > 0 && (
              <span className="chips">
                <span className="faint small">Did you mean</span>
                {originSt.suggestions.map((s) => (
                  <button key={s} type="button" className="chip chip--tiny" onClick={() => set("origin", s)}>{s}</button>
                ))}
              </span>
            )}
          </label>

          <StopChain origin={f.origin} stops={f.stops} places={places} onChange={(stops) => set("stops", stops)} />

          <div className="details__row3">
            <DatesField
              start={f.startDate}
              end={f.startDate ? returnDate(f) : ""}
              days={days}
              daysLocked={fixedNights !== null}
              onStart={(v) => set("startDate", v)}
              onDays={(n) => set("days", n)}
            />
            <TravelersField value={f.travelers} onChange={(n) => set("travelers", n)} />
            <BudgetField value={f.budget} perDay={perDay} onChange={(v) => set("budget", v)} />
          </div>

          <div className="details__row2">
            <fieldset className="field">
              <legend className="label">Interests &amp; activities</legend>
              <div className="chips">
                {INTERESTS.map((i) => (
                  <Chip key={i.key} selected={f.interests.includes(i.key)}
                        onClick={() => set("interests", f.interests.includes(i.key) ? f.interests.filter((x) => x !== i.key) : [...f.interests, i.key])}>
                    {i.label}
                  </Chip>
                ))}
              </div>
            </fieldset>
            <fieldset className="field">
              <legend className="label">Pace</legend>
              <div className="segmented" role="radiogroup">
                {PACES.map((p) => (
                  <button key={p.key} type="button" role="radio" aria-checked={f.pace === p.key} title={p.hint}
                          className={f.pace === p.key ? "on" : ""} onClick={() => set("pace", p.key)}>
                    {p.label}
                  </button>
                ))}
              </div>
            </fieldset>
          </div>

          {altOn && (
            <div className="alts">
              <p className="faint small">
                Places that suit {month ? `this month` : "your dates"}{f.interests.length ? " and your interests" : ""}. Tap one to add it as a stop.
              </p>
              {altState === "loading" && <p className="faint small">Finding places…</p>}
              {altState === "error" && <p className="form__error">Couldn&apos;t load suggestions. <button type="button" className="btn btn--link" onClick={loadAlternatives}>Try again</button></p>}
              {alts && altState === "idle" && (
                <ul className="alts__list">
                  {alts.filter((a) => !chosen.has(a.place.toLowerCase()) && !chosen.has(a.name.toLowerCase())).map((a) => (
                    <li key={a.name}>
                      <button type="button" className="alt" onClick={() => addStop(`${a.place}, ${a.state}`)}>
                        <span className="alt__name">{a.name} <Icon name="plus" size={14} /></span>
                        <span className="faint small">{a.state}</span>
                        <span className="muted small">{a.reasons.slice(0, 2).join(" · ") || a.tags.join(", ")}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div ref={errorRef}>
            {error && <p className="form__error" role="alert">{error}</p>}
            {unknown.map((u) => (
              <div key={`${u.field}${u.index}`} className="form__fix">
                <span className="small">
                  {u.suggestions.length ? <>Did you mean, for <strong>{u.place}</strong>:</> : (
                    <>Nothing matches <strong>{u.place}</strong>. Check the spelling, or try the nearest town.</>
                  )}
                </span>
                {u.suggestions.length > 0 && (
                  <div className="chips">
                    {u.suggestions.map((s) => (
                      <button key={s} type="button" className="chip chip--tiny" onClick={() => applyPlace(u, s)}>{s}</button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="details__foot">
            <label className="switch">
              <input type="checkbox" role="switch" checked={altOn} onChange={(e) => setAltOn(e.target.checked)} />
              <span className="switch__track" aria-hidden><span /></span>
              Suggest alternative stops
            </label>
            <button type="submit" className="btn btn--primary btn--cta" disabled={submitting}>
              {submitting ? "Starting…" : <>Build My Trip <Icon name="arrow" size={16} /></>}
            </button>
          </div>
        </form>
      </div>

      <aside className="planner__side">
        <section className="card preview" aria-labelledby="preview-title">
          <div className="card__head"><h2 id="preview-title">Live Route Preview</h2></div>
          <div className="preview__body">
            <RoutePreview points={points} />
            <div className="preview__summary">
              <div>
                <strong className="num">
                  {days} Day{days === 1 ? "" : "s"} · {1 + filled.length} Stop{filled.length ? "s" : ""}
                  {points.length > 1 ? ` · ~${(Math.round(routeKm / 10) * 10).toLocaleString("en-IN")} km` : ""}
                </strong>
                <span className="faint small">
                  {routeStatus.cls === "pill--good"
                    ? "Next step: build the trip for train routes, stays and a day-by-day plan"
                    : "Distances are straight-line × 1.25 until the trip is built"}
                </span>
              </div>
              <span className={`pill ${routeStatus.cls}`}>{routeStatus.text}</span>
            </div>
          </div>
        </section>
      </aside>
    </div>
  );
}
