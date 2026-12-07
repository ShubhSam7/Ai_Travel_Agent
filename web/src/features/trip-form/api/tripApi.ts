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
