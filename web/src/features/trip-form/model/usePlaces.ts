"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/shared/api/client";
import { resolvePlace, type ResolvedPlace } from "../api/tripApi";

export type PlaceStatus =
  | { state: "checking" }
  | { state: "ok"; place: ResolvedPlace }
  | { state: "missing"; suggestions: string[] }
  | { state: "error" }; // API unreachable: say nothing rather than call a place wrong

const known = new Map<string, PlaceStatus>(); // per page load; the API caches lookups for 30 days anyway
const key = (q: string) => q.trim().toLowerCase();

/** Look up each typed place (debounced) so the preview can draw it and a bad name shows on its stop. */
export function usePlaces(names: string[], delayMs = 450): Record<string, PlaceStatus> {
  const [, bump] = useState(0);
  const wanted = names.map(key).filter((q) => q.length >= 2);
  const sig = wanted.join("|");

  useEffect(() => {
    const todo = wanted.filter((q) => !known.has(q) || known.get(q)!.state === "error");
    if (!todo.length) return;
    const timer = setTimeout(() => {
      for (const q of todo) {
        known.set(q, { state: "checking" });
        resolvePlace(q, names) // the trip's other places help fix typos ("Sohja" near Jibhi → Shoja)
          .then((place) => known.set(q, { state: "ok", place }))
          .catch((e) => known.set(q, e instanceof ApiError && e.status === 404
            ? { state: "missing", suggestions: (e.data?.suggestions as string[] | undefined) ?? [] }
            : { state: "error" }))
          .finally(() => bump((n) => n + 1));
      }
      bump((n) => n + 1);
    }, delayMs);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, delayMs]);

  return Object.fromEntries(wanted.map((q) => [q, known.get(q) ?? { state: "checking" }]));
}

export const statusOf = (all: Record<string, PlaceStatus>, name: string): PlaceStatus | undefined =>
  name.trim().length >= 2 ? all[key(name)] : undefined;
