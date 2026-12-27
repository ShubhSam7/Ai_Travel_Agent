import type { IntakeQuestion, TripBrief, TripRequest, TripRequestDraft } from "@/shared/api/types";
import { addDaysISO } from "@/shared/lib/dates";
import { MONTH_NAMES, niceDate } from "@/shared/lib/format";

/** The five guided steps on the landing page, and the trip request they add up to. */
export type Style = "Budget" | "Balanced" | "Comfort";
export interface Journey {
  step: number;
  words: string; // where they want to go, as typed
  origin: string;
  from: string;
  to: string;
  adults: number;
  kids: number;
  style: Style;
  budget: string;
  wishes: string;
  draft: TripRequestDraft | null; // what the AI understood from `words`
  readWords: string; // the words `draft` came from
  brief: TripBrief | null; // the hard limits it understood, as the traveller left them
  asks: IntakeQuestion[]; // what it couldn't settle by itself, e.g. which of two towns
  dropped: string[]; // stops it understood that the traveller removed
}
export const EMPTY_JOURNEY: Journey = { step: 0, words: "", origin: "", from: "", to: "", adults: 2, kids: 0, style: "Balanced", budget: "", wishes: "", draft: null, readWords: "", brief: null, asks: [], dropped: [] };

export const STYLES: { key: Style; text: string }[] = [
  { key: "Budget", text: "Trains, shared rides and simple homestays. The most trip for your money." },
  { key: "Balanced", text: "Comfortable stays, and the faster route when it’s worth it." },
  { key: "Comfort", text: "Fewer changes, better rooms and private transfers." },
];

export const MAX_DAYS = 30;
export const tripLength = (j: Pick<Journey, "from" | "to">) => (j.from && j.to ? Math.round((Date.parse(j.to) - Date.parse(j.from)) / 86_400_000) + 1 : 0);
export const stopsOf = (j: Journey) => (j.draft?.stops ?? []).filter((s) => !j.dropped.includes(s.place));

/** Fill in what the traveller already said ("from Pune, 5 days in March, 40k") without touching what they've set themselves.
 *  Not set by them, so replaced: what an earlier reading filled in, and the `home` city this browser remembers. */
export function applyReading(j: Journey, d: TripRequestDraft, words: string, brief: TripBrief | null = null, questions: IntakeQuestion[] = [], home = ""): Journey {
  // Origin, dates and people have their own steps; only a question about a place needs asking here.
  const next: Journey = { ...j, draft: d, readWords: words, brief, asks: questions.filter((q) => q.field === "place" && q.options.length > 0), dropped: [] };
  const was = j.draft;
  if (d.origin && (!j.origin.trim() || j.origin === home || j.origin === was?.origin)) next.origin = d.origin;
  if (d.start_date && (!j.from || j.from === was?.start_date)) {
    next.from = d.start_date;
    const days = d.days ?? (d.return_date ? tripLength({ from: d.start_date, to: d.return_date }) : 0);
    if (days > 0) next.to = addDaysISO(d.start_date, Math.min(days, MAX_DAYS) - 1);
  }
  if (d.travelers && j.adults === EMPTY_JOURNEY.adults && !j.kids) next.adults = Math.min(d.travelers, 20);
  if (d.budget_inr && (!j.budget || j.budget === String(was?.budget_inr))) next.budget = String(d.budget_inr);
  return next;
}

/** One thing the AI understood, and how to take it back. */
export interface Understood { key: string; text: string; tone: "want" | "avoid"; without: (j: Journey) => Journey }

export function understood(j: Journey): Understood[] {
  const b = j.brief, d = j.draft, out: Understood[] = [];
  const edit = (p: (x: TripBrief) => Partial<TripBrief>) => (s: Journey): Journey => (s.brief ? { ...s, brief: { ...s.brief, ...p(s.brief) } } : s);
  if (b?.region) out.push({ key: "region", text: b.region.name, tone: "want", without: edit(() => ({ region: null })) });
  for (const s of stopsOf(j)) out.push({ key: `stop:${s.place}`, text: s.place.split(",")[0], tone: "want", without: (x) => ({ ...x, dropped: [...x.dropped, s.place] }) });
  if (b?.days_max) out.push({ key: "days", text: b.days_min && b.days_min < b.days_max ? `${b.days_min}–${b.days_max} days` : `${b.days_max} day${b.days_max > 1 ? "s" : ""}`, tone: "want", without: edit(() => ({ days_min: null, days_max: null })) });
  if (b?.month) out.push({ key: "month", text: `In ${MONTH_NAMES[b.month - 1]}`, tone: "want", without: (x) => ({ ...edit(() => ({ month: null }))(x), ...(x.from === d?.start_date ? { from: "", to: "" } : {}), draft: x.draft && { ...x.draft, start_date: null } }) });
  if (d?.origin && j.origin === d.origin) out.push({ key: "origin", text: `From ${d.origin.split(",")[0]}`, tone: "want", without: (x) => ({ ...x, origin: "", draft: x.draft && { ...x.draft, origin: null } }) });
  if (d?.budget_inr && j.budget === String(d.budget_inr)) out.push({ key: "budget", text: `Budget ₹${d.budget_inr.toLocaleString("en-IN")}`, tone: "want", without: (x) => ({ ...x, budget: "", draft: x.draft && { ...x.draft, budget_inr: null } }) });
  if (b?.people) out.push({ key: "people", text: b.people === 1 ? "Just you" : `${b.people} people`, tone: "want", without: edit(() => ({ people: null, who: "" })) });
  for (const m of b?.must_haves ?? []) out.push({ key: `must:${m}`, text: m, tone: "want", without: edit((x) => ({ must_haves: x.must_haves.filter((y) => y !== m) })) });
  for (const a of b?.avoid ?? []) out.push({ key: `avoid:${a}`, text: `Avoid ${a}`, tone: "avoid", without: edit((x) => ({ avoid: x.avoid.filter((y) => y !== a) })) });
  if (d?.start_date && j.from === d.start_date && !b?.month) out.push({ key: "date", text: `Starting ${niceDate(d.start_date)}`, tone: "want", without: (x) => ({ ...x, from: "", to: "", draft: x.draft && { ...x.draft, start_date: null } }) });
  for (const i of d?.interests ?? []) out.push({ key: `interest:${i}`, text: i[0].toUpperCase() + i.slice(1), tone: "want", without: (x) => ({ ...x, draft: x.draft && { ...x.draft, interests: x.draft.interests?.filter((y) => y !== i) } }) });
  if (d?.pace) out.push({ key: "pace", text: `${d.pace[0].toUpperCase()}${d.pace.slice(1)} pace`, tone: "want", without: (x) => ({ ...x, draft: x.draft && { ...x.draft, pace: null } }) });
  return out;
}

/** Settle a question about a place: the stop (or home city) that was meant becomes the one chosen. */
export function answerPlace(j: Journey, q: IntakeQuestion, choice: string): Journey {
  const bare = choice.split(",")[0].trim().toLowerCase(), same = (p: string) => p.split(",")[0].trim().toLowerCase() === bare;
  return { ...j, asks: j.asks.filter((x) => x !== q && x.text !== q.text), origin: same(j.origin) ? choice : j.origin,
           draft: j.draft && { ...j.draft, stops: j.draft.stops?.map((s) => (same(s.place) ? { ...s, place: choice } : s)) } };
}

export function problem(j: Journey): string | null {
  if (!j.words.trim()) return "Tell us where you’d like to go.";
  if (!j.origin.trim()) return "Where are you starting from?";
  if (!j.from || !j.to) return "Pick your first and last day.";
  if (tripLength(j) > MAX_DAYS) return `Trips can be up to ${MAX_DAYS} days.`;
  if (j.adults + j.kids > 20) return "Up to 20 travellers.";
  if (j.budget && Number(j.budget) < 1000) return "The budget should be at least ₹1,000, or left empty.";
  return null;
}

export function toJourneyRequest(j: Journey): TripRequest {
  const style = STYLES.find((s) => s.key === j.style)!;
  const said = [j.words.trim(), j.wishes.trim() && `Wishes: ${j.wishes.trim()}`, j.kids > 0 && `Travelling with ${j.kids} child${j.kids > 1 ? "ren" : ""}.`,
                j.style !== "Balanced" && `Travel style: ${j.style}. ${style.text}`].filter(Boolean).join(" · ");
  // The calendar and the counter are the last word on days and people.
  const brief = j.brief && { ...j.brief, named_places: stopsOf(j).map((s) => s.place), open: stopsOf(j).length === 0, people: j.adults + j.kids, month: null,
                             days_min: Math.min(j.brief.days_min ?? tripLength(j), tripLength(j)), days_max: Math.max(j.brief.days_max ?? tripLength(j), tripLength(j)) };
  return {
    origin: j.origin.trim(),
    stops: stopsOf(j).map((s) => ({ place: s.place, nights: s.nights ?? null })),
    start_date: j.from,
    days: tripLength(j),
    budget_inr: j.budget ? Number(j.budget) : null,
    travelers: j.adults + j.kids,
    interests: j.draft?.interests ?? [],
    pace: j.draft?.pace ?? "moderate",
    description: said.slice(0, 2000),
    ...(brief ? { brief } : {}),
  };
}
