import type { AgentName, ProgressEvent, StepStatus } from "@/shared/api/types";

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
    if (isThought(e)) continue;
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

export const isThought = (e: ProgressEvent) => e.step === "__thought__" || e.type === "agent_thought" || e.type === "critic_check";

export interface Thought {
  i: number;
  agent: AgentName;
  text: string;
  verdict?: ProgressEvent["verdict"];
}

export const AGENT_LABEL: Record<AgentName, string> = {
  brain: "Brain", scout: "Scout", transit: "Transit", stays: "Stays", critic: "Critic",
};

/** The agents' reasoning, in order. Plans made before the agents existed have none. */
export function thoughts(events: ProgressEvent[]): Thought[] {
  return events
    .filter(isThought)
    .map((e) => ({ i: e.i, agent: (e.agent ?? (e.label as AgentName) ?? "brain") as AgentName, text: e.message, verdict: e.verdict }))
    .filter((t) => t.agent in AGENT_LABEL && t.text);
}
