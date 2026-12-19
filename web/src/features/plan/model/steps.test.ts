import { describe, expect, it } from "vitest";

import type { ProgressEvent } from "@/shared/api/types";
import { stepStates, thoughts } from "./steps";

const ev = (i: number, e: Partial<ProgressEvent>): ProgressEvent =>
  ({ i, step: "season", status: "done", message: "", t: 100 + i, ...e }) as ProgressEvent;

describe("agent thoughts in the progress log", () => {
  const events = [
    ev(0, { step: "__meta__", status: "running", message: "3" }),
    ev(1, { step: "__thought__", type: "agent_thought", agent: "brain", message: "Quiet hills, slow pace." }),
    ev(2, { step: "season", status: "running", label: "Season" }),
    ev(3, { step: "season", status: "done", label: "Season", message: "Ideal" }),
    ev(4, { step: "__thought__", type: "critic_check", agent: "critic", message: "Found 1 problem.", verdict: "revise" }),
  ];

  it("keeps thoughts out of the technical steps", () => {
    const { steps, total } = stepStates(events);
    expect(steps.map((s) => s.key)).toEqual(["season"]);
    expect(total).toBe(3);
  });

  it("lists the agents' reasoning in order", () => {
    expect(thoughts(events)).toEqual([
      { i: 1, agent: "brain", text: "Quiet hills, slow pace.", verdict: undefined },
      { i: 4, agent: "critic", text: "Found 1 problem.", verdict: "revise" },
    ]);
  });

  it("old plans have no thoughts", () => {
    expect(thoughts(events.filter((e) => e.step !== "__thought__"))).toEqual([]);
  });
});
