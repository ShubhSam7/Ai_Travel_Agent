import { apiGet } from "@/shared/api/client";
import type { PlanRecord } from "@/shared/api/types";

export function fetchPlanRecord(slug: string) {
  return apiGet<PlanRecord>(`/api/plans/${encodeURIComponent(slug)}`);
}
