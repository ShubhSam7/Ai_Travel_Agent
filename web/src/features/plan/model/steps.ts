import type { ProgressEvent, StepStatus } from "@/shared/api/types";

export interface StepState {
  key: string;
  label: string;
  status: StepStatus | "pending";
  message?: string;
  seconds?: number;
}

/** Steps in the order they started. The planner announces the total in a "__meta__" event. */
export function stepStates(events: ProgressEvent[]): { steps: StepState[]; total: number } {
  const order: string[] = [];
  const started: Record<string, number> = {};
  const latest: Record<string, ProgressEvent> = {};
  let total = 0;
  for (const e of events) {
    if (e.step === "__meta__") {
      total = Number(e.message) || 0;
      continue;
    }
    if (!(e.step in latest)) order.push(e.step);
    if (e.status === "running") started[e.step] ??= e.t;
    latest[e.step] = e;
  }
  const steps = order.map((key) => {
    const e = latest[key];
    const seconds = e.status !== "running" && started[key] ? Math.max(0, e.t - started[key]) : undefined;
    return { key, label: e.label ?? key, status: e.status, message: e.status === "running" ? undefined : e.message, seconds };
  });
  return { steps, total: Math.max(total, steps.length) };
}
