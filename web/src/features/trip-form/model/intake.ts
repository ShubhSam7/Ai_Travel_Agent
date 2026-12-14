import type { TripRequestDraft } from "@/shared/api/types";
import { INTERESTS, newStop, type FormState } from "./form";

const KNOWN = new Set<string>(INTERESTS.map((i) => i.key));

const daysBetween = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000) + 1;

/** Apply what the AI understood to the form. Fields it didn't mention keep whatever the user already has. */
export function applyDraft(f: FormState, d: TripRequestDraft): FormState {
  const next: FormState = { ...f };
  if (d.origin) next.origin = d.origin;
  if (d.stops?.length) next.stops = d.stops.map((s) => newStop(s.place, s.nights == null ? "" : String(s.nights)));
  if (d.start_date) next.startDate = d.start_date;
  if (d.days) next.days = Math.min(d.days, 30);
  else if (d.start_date && d.return_date) next.days = Math.min(Math.max(daysBetween(d.start_date, d.return_date), 1), 30);
  if (d.budget_inr) next.budget = String(d.budget_inr);
  if (d.travelers) next.travelers = Math.min(d.travelers, 20);
  if (d.interests?.length) next.interests = d.interests.filter((i) => KNOWN.has(i));
  if (d.pace) next.pace = d.pace;
  return next;
}
