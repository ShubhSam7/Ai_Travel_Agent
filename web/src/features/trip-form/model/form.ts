import type { Pace, TripRequest } from "@/shared/api/types";
import { addDaysISO, todayISO } from "@/shared/lib/dates";

export const INTERESTS = [
  { key: "trekking", label: "🥾 Trekking" },
  { key: "water", label: "🌊 Water Sports" },
  { key: "beach", label: "🏖️ Beaches" },
  { key: "nature", label: "🌿 Nature" },
  { key: "sightseeing", label: "📸 Sightseeing" },
  { key: "culture", label: "🛕 Culture" },
  { key: "food", label: "🍛 Local Food" },
  { key: "adventure", label: "🪂 Adventure" },
] as const;

export const PACES: { key: Pace; label: string; hint: string }[] = [
  { key: "relaxed", label: "Relaxed", hint: "2 sights a day" },
  { key: "moderate", label: "Balanced", hint: "3 sights a day" },
  { key: "packed", label: "Fast-paced", hint: "4 sights a day" },
];

export interface StopDraft {
  id: number;
  place: string;
  nights: string; // "" = let the planner decide
}

export interface FormState {
  origin: string;
  stops: StopDraft[];
  startDate: string;
  days: number;
  budget: string;
  travelers: number;
  interests: string[];
  pace: Pace;
  description: string; // the user's own words from "Describe your trip" (the AI replies in the same style)
}

let nextId = 1;
export const newStop = (place = "", nights = ""): StopDraft => ({ id: nextId++, place, nights });

/** Default start date. Clock-dependent, so the form sets it after mount (never during server render). */
export const defaultStartDate = () => addDaysISO(todayISO(), 30);

export const EMPTY: FormState = {
  origin: "",
  stops: [{ id: 0, place: "", nights: "" }], // fixed id: identical on server and client
  startDate: "", // filled in on mount — see TripForm
  days: 4,
  budget: "",
  travelers: 2,
  interests: [],
  pace: "moderate",
  description: "",
};

// Examples are only built on click (event handlers), so reading the clock here is safe.
const nextOct = () => `${new Date().getFullYear() + (new Date().getMonth() >= 9 ? 1 : 0)}`;

export const example = (): FormState => ({
  origin: "Delhi",
  stops: [newStop("Mussoorie")],
  startDate: `${nextOct()}-10-08`,
  days: 4,
  budget: "40000",
  travelers: 2,
  interests: ["nature", "trekking"],
  pace: "moderate",
  description: "",
});

export const exampleMulti = (): FormState => ({
  origin: "Pune",
  stops: [newStop("Goa", "2"), newStop("Gokarna", "2")],
  startDate: `${nextOct()}-11-12`,
  days: 5,
  budget: "40000",
  travelers: 3,
  interests: ["beach", "water", "food"],
  pace: "moderate",
  description: "",
});

export const filledStops = (f: FormState) => f.stops.filter((s) => s.place.trim());

/** All stops have nights → the trip length follows from them. */
export function nightsFixed(f: FormState): number | null {
  const st = filledStops(f);
  if (!st.length || st.some((s) => s.nights === "")) return null;
  return st.reduce((n, s) => n + Number(s.nights), 0);
}

export function tripDays(f: FormState): number {
  const n = nightsFixed(f);
  return n !== null ? n + 1 : f.days;
}

export function validate(f: FormState): string | null {
  if (!f.origin.trim()) return "Where are you starting from?";
  if (!f.startDate) return "Pick a start date.";
  if (f.startDate < todayISO()) return "The start date is in the past.";
  const st = filledStops(f);
  if (st.some((s) => s.nights !== "" && (!/^\d+$/.test(s.nights) || Number(s.nights) > 30))) return "Nights should be 0–30.";
  const fixed = nightsFixed(f);
  if (fixed === null) {
    if (f.days < 1 || f.days > 30) return "Trips can be 1–30 days.";
    const given = st.reduce((n, s) => n + (s.nights ? Number(s.nights) : 0), 0);
    const open = st.filter((s) => s.nights === "").length;
    if (given + open > f.days - 1 && st.length > 1) return `${f.days} days isn't enough for ${st.length} stops — add days or set nights.`;
  } else if (fixed + 1 > 30) return "Trips can be up to 30 days.";
  if (f.travelers < 1 || f.travelers > 20) return "1–20 travellers.";
  if (f.budget && (!/^\d+$/.test(f.budget) || Number(f.budget) < 1000)) return "Budget should be a number in ₹ (at least 1,000).";
  return null;
}

export function toRequest(f: FormState): TripRequest {
  const st = filledStops(f);
  return {
    origin: f.origin.trim(),
    stops: st.map((s) => ({ place: s.place.trim(), nights: s.nights === "" ? null : Number(s.nights) })),
    start_date: f.startDate,
    days: tripDays(f),
    budget_inr: f.budget ? Number(f.budget) : null,
    travelers: f.travelers,
    interests: f.interests,
    pace: f.pace,
    description: f.description || null,
  };
}

export function returnDate(f: FormState): string {
  return addDaysISO(f.startDate, tripDays(f) - 1);
}

/** A restored form keeps its stop ids; new stops must not reuse them (they're React keys). */
export function reviveForm(f: FormState): FormState {
  const stops = f.stops?.length ? f.stops : EMPTY.stops;
  nextId = Math.max(nextId, ...stops.map((s) => s.id + 1));
  return { ...EMPTY, ...f, stops };
}

/** The form that would send this request: used to edit a trip again from its plan page. */
export function fromRequest(r: TripRequest): FormState {
  const stops = r.stops?.length ? r.stops : r.destination ? [{ place: r.destination, nights: null }] : [];
  return reviveForm({
    origin: r.origin,
    stops: stops.length ? stops.map((s) => newStop(s.place, s.nights == null ? "" : String(s.nights))) : [newStop()],
    startDate: r.start_date && r.start_date >= todayISO() ? r.start_date : defaultStartDate(),
    days: r.days ?? EMPTY.days,
    budget: r.budget_inr ? String(r.budget_inr) : "",
    travelers: r.travelers,
    interests: r.interests,
    pace: r.pace,
    description: r.description ?? "",
  });
}
