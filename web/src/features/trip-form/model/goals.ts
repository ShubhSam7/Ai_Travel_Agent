import { EMPTY, type FormState } from "./form";

/**
 * What the traveller wants from the trip: the first question on the home page. A goal is only a friendlier way
 * to set the form's interests and pace, so it isn't stored: whether it's picked is read back from the form.
 * No interest belongs to two goals, so unpicking one never changes another.
 */
export const GOALS = [
  { key: "mountains", photo: "hills", emoji: "🥾", label: "Get into the hills", hint: "Treks, valleys and forests", interests: ["trekking", "nature"] },
  { key: "sea", photo: "sea", emoji: "🏖️", label: "Unwind by the sea", hint: "Beaches and water sports", interests: ["beach", "water"] },
  { key: "culture", photo: "culture", emoji: "🛕", label: "See history and culture", hint: "Temples, forts and famous sights", interests: ["culture", "sightseeing"] },
  { key: "food", photo: "food", emoji: "🍛", label: "Eat like a local", hint: "Street food and regional dishes", interests: ["food"] },
  { key: "adventure", photo: "adventure", emoji: "🪂", label: "Try something daring", hint: "Adventure sports and big days out", interests: ["adventure"] },
  { key: "rest", photo: "slow", emoji: "🌅", label: "Take it slow", hint: "Fewer sights a day, more free time", interests: [], pace: "relaxed" },
] as const satisfies readonly { key: string; photo: string; emoji: string; label: string; hint: string; interests: readonly string[]; pace?: FormState["pace"] }[];

export type Goal = (typeof GOALS)[number];

const paceOf = (g: Goal) => ("pace" in g ? g.pace : undefined);

export function hasGoal(f: FormState, g: Goal): boolean {
  const pace = paceOf(g);
  return pace ? f.pace === pace : g.interests.some((i) => f.interests.includes(i));
}

export function toggleGoal(f: FormState, g: Goal): FormState {
  const on = hasGoal(f, g);
  const pace = paceOf(g);
  if (pace) return { ...f, pace: on ? EMPTY.pace : pace };
  const mine: readonly string[] = g.interests;
  const others = f.interests.filter((i) => !mine.includes(i));
  return { ...f, interests: on ? others : [...others, ...mine] };
}
