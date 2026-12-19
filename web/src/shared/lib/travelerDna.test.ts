import { beforeEach, describe, expect, it } from "vitest";

import type { TripRequest } from "@/shared/api/types";
import { budgetStyle, clearDna, dnaPayload, hasDna, learnHint, loadDna, rememberHint, rememberRequest } from "./travelerDna";

const req: TripRequest = { origin: "Pune", days: 5, travelers: 2, budget_inr: 15000, interests: [], pace: "relaxed" };

beforeEach(() => {
  const store: Record<string, string> = {};
  globalThis.localStorage = {
    getItem: (k: string) => store[k] ?? null,
    setItem: (k: string, v: string) => void (store[k] = v),
    removeItem: (k: string) => void delete store[k],
  } as Storage;
  globalThis.window = { dispatchEvent: () => true } as unknown as Window & typeof globalThis;
});

describe("Traveler DNA", () => {
  it("starts empty and sends nothing", () => {
    expect(hasDna(loadDna())).toBe(false);
    expect(dnaPayload()).toBeUndefined();
  });

  it("learns home city, pace and budget style from a submitted trip", () => {
    rememberRequest(req);
    expect(dnaPayload()).toEqual({ homeCity: "Pune", preferredPace: "relaxed", budgetStyle: "shoestring",
                                   transitPreferences: [], dislikes: [] });
  });

  it("keeps lasting preferences from the chat, without duplicates", () => {
    rememberHint({ kind: "dislike", value: "overnight buses" });
    rememberHint({ kind: "dislike", value: "Overnight buses" });
    rememberHint({ kind: "transit", value: "trains over buses" });
    rememberHint({ kind: "pace", value: "warp speed" }); // not a pace: ignored
    const d = loadDna();
    expect(d.dislikes).toEqual(["overnight buses"]);
    expect(d.transitPreferences).toEqual(["trains over buses"]);
    expect(d.preferredPace).toBeUndefined();
    expect(learnHint(d, { kind: "pace", value: "packed" }).preferredPace).toBe("packed");
  });

  it("clears everything", () => {
    rememberRequest(req);
    clearDna();
    expect(dnaPayload()).toBeUndefined();
  });

  it("budget style per person per day", () => {
    expect(budgetStyle({ budget_inr: 100000, travelers: 2, days: 5 })).toBe("comfort");
    expect(budgetStyle({ budget_inr: 40000, travelers: 2, days: 5 })).toBe("mid-range");
    expect(budgetStyle({ budget_inr: null, travelers: 2, days: 5 })).toBeUndefined();
  });
});
