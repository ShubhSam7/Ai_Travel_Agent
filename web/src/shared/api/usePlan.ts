"use client";

import { useEffect, useState } from "react";

import { apiGet, streamUrl } from "@/shared/api/client";
import type { PlanRecord, ProgressEvent } from "@/shared/api/types";

export function getPlan(slug: string) {
  return apiGet<PlanRecord>(`/api/plans/${slug}`);
}

/** Loads a plan and, while it is still being made, follows its live progress over SSE. */
export function usePlan(slug: string) {
  const [record, setRecord] = useState<PlanRecord | null>(null);
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let source: EventSource | null = null;

    const refresh = () =>
      getPlan(slug)
        .then((r) => {
          if (cancelled) return;
          setRecord(r);
          setEvents(r.events);
        })
        .catch((e) => !cancelled && setError((e as Error).message));

    getPlan(slug)
      .then((r) => {
        if (cancelled) return;
        setRecord(r);
        setEvents(r.events);
        if (r.status !== "running") return;
        source = new EventSource(streamUrl(`/api/plans/${slug}/events`));
        const onEvent = (m: Event) => {
          const e = JSON.parse((m as MessageEvent).data) as ProgressEvent;
          setEvents((prev) => (prev.some((p) => p.i === e.i) ? prev : [...prev, e]));
        };
        // Technical steps, plus the agents' reasoning (same log, named events).
        for (const name of ["progress", "agent_thought", "critic_check"]) source.addEventListener(name, onEvent);
        const finish = () => {
          source?.close();
          refresh();
        };
        source.addEventListener("done", finish);
        source.addEventListener("failed", finish);
        source.onerror = () => {
          // Browser auto-reconnects; if the plan finished meanwhile, just reload it.
          if (source?.readyState === EventSource.CLOSED) refresh();
        };
      })
      .catch((e) => !cancelled && setError((e as Error).message));

    return () => {
      cancelled = true;
      source?.close();
    };
  }, [slug]);

  return { record, events, error };
}
