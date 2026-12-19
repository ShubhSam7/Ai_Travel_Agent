import { apiGet, apiPost, apiStream } from "@/shared/api/client";
import type { AgentName, ChatEntry, RefinePatch } from "@/shared/api/types";

export function getChat(slug: string) {
  return apiGet<ChatEntry[]>(`/api/plans/${slug}/chat`);
}

export type ChatEvent =
  | { type: "token"; text: string }
  | { type: "tool"; name: string; label: string }
  | { type: "proposal"; patch: RefinePatch }
  | { type: "dna_hint"; kind: string; value: string }
  | { type: "replanning"; slug: string; summary: string }
  | { type: "agent_thought" | "critic_check"; agent: AgentName; message: string }
  | { type: "plan_updated"; slug: string; parent?: string | null; plan: unknown }
  | { type: "done"; content: string; proposal?: RefinePatch }
  | { type: "error"; error: string };

/** One chat turn, streamed: tool status lines, answer tokens, an optional change proposal, then done. */
export function sendChat(slug: string, message: string, onEvent: (e: ChatEvent) => void, signal?: AbortSignal) {
  // Events sent by the server outside the model's turn carry their name in the SSE event field.
  return apiStream(`/api/plans/${slug}/chat`, { message }, (event, data) =>
    onEvent({ ...(data as object), type: (data as { type?: string }).type ?? event } as ChatEvent), signal);
}

/** Apply a proposal: creates a new version of the plan (new link) and returns its slug. */
export function applyPatch(slug: string, patch: RefinePatch) {
  return apiPost<{ slug: string; summary: string }>(`/api/plans/${slug}/refine`, { patch });
}
