import { apiGet, apiPost, apiStream } from "@/shared/api/client";
import type { ChatEntry, RefinePatch } from "@/shared/api/types";

export function getChat(slug: string) {
  return apiGet<ChatEntry[]>(`/api/plans/${slug}/chat`);
}

export type ChatEvent =
  | { type: "token"; text: string }
  | { type: "tool"; name: string; label: string }
  | { type: "proposal"; patch: RefinePatch }
  | { type: "done"; content: string; proposal?: RefinePatch }
  | { type: "error"; error: string };

/** One chat turn, streamed: tool status lines, answer tokens, an optional change proposal, then done. */
export function sendChat(slug: string, message: string, onEvent: (e: ChatEvent) => void, signal?: AbortSignal) {
  return apiStream(`/api/plans/${slug}/chat`, { message }, (_event, data) => onEvent(data as ChatEvent), signal);
}

/** Apply a proposal: creates a new version of the plan (new link) and returns its slug. */
export function applyPatch(slug: string, patch: RefinePatch) {
  return apiPost<{ slug: string; summary: string }>(`/api/plans/${slug}/refine`, { patch });
}
