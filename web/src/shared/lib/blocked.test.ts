import { describe, expect, it } from "vitest";

import { blockedReason } from "./blocked";

describe("a plan the final check stopped", () => {
  it("gives the reason only when the plan is blocked", () => {
    const review = { issues: [], summary: "Not possible in 3 days" };
    expect(blockedReason({ review: { ...review, status: "blocked" } })).toBe("Not possible in 3 days");
    expect(blockedReason({ review: { ...review, status: "revised" } })).toBeNull();
    expect(blockedReason({ review: null })).toBeNull(); // plans saved before the check existed
    expect(blockedReason(null)).toBeNull();
  });
});
