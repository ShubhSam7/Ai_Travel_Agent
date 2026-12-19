import type { TripRequest, TripRequestDraft } from "@/shared/api/types";
import { addDaysISO } from "@/shared/lib/dates";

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
  dropped: string[]; // stops it understood that the traveller removed
}
export const EMPTY_JOURNEY: Journey = { step: 0, words: "", origin: "", from: "", to: "", adults: 2, kids: 0, style: "Balanced", budget: "", wishes: "", draft: null, readWords: "", dropped: [] };

export const STYLES: { key: Style; text: string }[] = [
  { key: "Budget", text: "Trains, shared rides and simple homestays. The most trip for your money." },
  { key: "Balanced", text: "Comfortable stays, and the faster route when it’s worth it." },
  { key: "Comfort", text: "Fewer changes, better rooms and private transfers." },
];

export const MAX_DAYS = 30;
export const tripLength = (j: Pick<Journey, "from" | "to">) => (j.from && j.to ? Math.round((Date.parse(j.to) - Date.parse(j.from)) / 86_400_000) + 1 : 0);
export const stopsOf = (j: Journey) => (j.draft?.stops ?? []).filter((s) => !j.dropped.includes(s.place));

/** Fill in what the traveller already said ("from Pune, 5 days in March, 40k") without touching what they've set. */
export function applyReading(j: Journey, d: TripRequestDraft, words: string): Journey {
  const next: Journey = { ...j, draft: d, readWords: words, dropped: [] };
  if (d.origin && !j.origin.trim()) next.origin = d.origin;
  if (d.start_date && !j.from) {
    next.from = d.start_date;
    const days = d.days ?? (d.return_date ? tripLength({ from: d.start_date, to: d.return_date }) : 0);
    if (days > 0) next.to = addDaysISO(d.start_date, Math.min(days, MAX_DAYS) - 1);
  }
  if (d.travelers && j.adults === EMPTY_JOURNEY.adults && !j.kids) next.adults = Math.min(d.travelers, 20);
  if (d.budget_inr && !j.budget) next.budget = String(d.budget_inr);
  return next;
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
  };
}
