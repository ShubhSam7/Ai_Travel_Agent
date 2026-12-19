import { apiGet, apiPost } from "@/shared/api/client";
import type { TripRequest } from "@/shared/api/types";

export interface Suggestion {
  name: string;
  place: string;
  state: string;
  score: number;
  tags: string[];
  reasons: string[];
}

export function fetchSuggestions(month: number, interests: string[], budgetPerDay?: number) {
  const q = new URLSearchParams({ month: String(month), interests: interests.join(",") });
  if (budgetPerDay) q.set("budget_per_day", String(budgetPerDay));
  return apiGet<Suggestion[]>(`/api/suggest?${q}`);
}

export function createPlan(req: TripRequest) {
  return apiPost<{ slug: string }>("/api/plans", req);
}

export interface OrderResult {
  order: string[];
  km_before: number;
  km_after: number;
  saved_km: number;
}

export function suggestOrder(origin: string, stops: string[]) {
  return apiPost<OrderResult>("/api/order", { origin, stops });
}

/** The request a saved plan was made from, to put back in the form ("Edit and try again"). */
export async function fetchPlanRequest(slug: string): Promise<TripRequest> {
  return (await apiGet<{ request: TripRequest }>(`/api/plans/${encodeURIComponent(slug)}`)).request;
}

export interface ResolvedPlace {
  query: string;
  name: string;
  state: string | null;
  lat: number;
  lon: number;
}

export interface Gateway { city: string; km: number; air: boolean }

/** Big cities near a smaller town. Empty for a big city, or when the place isn't known. */
export function gatewaysNear(place: string) {
  return apiGet<Gateway[]>(`/api/gateways?place=${encodeURIComponent(place)}`, 0);
}

/** The town at a location the traveller chose to share. Rounded to about a kilometre before it's sent. */
export function townAt(lat: number, lon: number) {
  return apiGet<{ name: string; state: string }>(`/api/places/near?lat=${lat.toFixed(2)}&lon=${lon.toFixed(2)}`, 0);
}

/** Where a typed place is (for the live route preview). Throws ApiError 404 with `data.suggestions` if unknown. */
export function resolvePlace(q: string, near: string[] = []) {
  const qs = new URLSearchParams({ q });
  near.filter((n) => n.trim() && n.trim() !== q).slice(0, 10).forEach((n) => qs.append("near", n.trim()));
  return apiGet<ResolvedPlace>(`/api/places/resolve?${qs}`, 0);
}
