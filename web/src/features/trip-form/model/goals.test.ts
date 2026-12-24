import { describe, expect, it } from "vitest";

import { EMPTY, INTERESTS } from "./form";
import { GOALS, hasGoal, toggleGoal } from "./goals";

const goal = (key: string) => GOALS.find((g) => g.key === key)!;

describe("goals", () => {
  it("cover every interest exactly once", () => {
    expect(GOALS.flatMap((g) => [...g.interests]).sort()).toEqual(INTERESTS.map((i) => i.key).sort());
  });

  it("set interests and undo only their own", () => {
    const both = toggleGoal(toggleGoal(EMPTY, goal("mountains")), goal("food"));
    expect(both.interests).toEqual(["trekking", "nature", "food"]);
    expect(toggleGoal(both, goal("mountains")).interests).toEqual(["food"]);
  });

  it("set the pace and put the default back", () => {
    const slow = toggleGoal(EMPTY, goal("rest"));
    expect(slow.pace).toBe("relaxed");
    expect(toggleGoal(slow, goal("rest")).pace).toBe(EMPTY.pace);
  });

  it("start unpicked, and follow edits made in the form", () => {
    expect(GOALS.some((g) => hasGoal(EMPTY, g))).toBe(false);
    expect(hasGoal({ ...EMPTY, interests: ["nature"] }, goal("mountains"))).toBe(true);
  });
});
