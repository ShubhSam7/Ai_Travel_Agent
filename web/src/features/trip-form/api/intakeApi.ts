import { apiPost } from "@/shared/api/client";
import type { ChatMessage, IntakeResult, TripRequestDraft } from "@/shared/api/types";

/** Free text → trip draft + follow-up questions. Stateless: the whole conversation goes each time. */
export function readTrip(messages: ChatMessage[], draft: TripRequestDraft | null) {
  return apiPost<IntakeResult>("/api/intake", { messages, draft });
}
