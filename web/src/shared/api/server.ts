import { API_BASE } from "./client";
import type { PlanRecord } from "./types";

/** A plan fetched on the server (link previews). Never throws: null on error or after 4 s, so a slow
 *  or sleeping API can't stall a WhatsApp/X preview. Cached for 5 minutes. */
export async function fetchPlanForPreview(slug: string): Promise<PlanRecord | null> {
  try {
    const res = await fetch(`${API_BASE}/api/plans/${encodeURIComponent(slug)}`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(4000),
    });
    return res.ok ? ((await res.json()) as PlanRecord) : null;
  } catch {
    return null;
  }
}
