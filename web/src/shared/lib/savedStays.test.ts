import { beforeEach, describe, expect, it } from "vitest";

import type { Stay } from "@/shared/api/types";
import { groupByCity, listSavedStays, removeSavedStay, saveStay, stayKey } from "./savedStays";

// Node has no browser storage: a minimal in-memory stand-in.
const store = new Map<string, string>();
Object.assign(globalThis, {
  localStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) },
  window: { dispatchEvent: () => true },
});

const stay = (name: string, low?: number): Stay =>
  ({ name, kind: "hotel", source: "osm", price_per_night: low ? { low_inr: low, high_inr: low * 2 } : null }) as Stay;

beforeEach(() => store.clear());

describe("saved stays", () => {
  it("saves, de-duplicates and removes", () => {
    saveStay(stay("Pine Wood", 2500), "Shillong, Meghalaya", "abc123", "Lalitpur → Shillong");
    saveStay(stay("Pine Wood", 2500), "Shillong, Meghalaya", "abc123", "Lalitpur → Shillong"); // same stay again
    expect(listSavedStays()).toHaveLength(1);
    removeSavedStay(stayKey("abc123", "Shillong, Meghalaya", "Pine Wood"));
    expect(listSavedStays()).toEqual([]);
  });

  it("groups by city and sorts each city by nightly rate, unknown prices last", () => {
    saveStay(stay("Costly Inn", 6000), "Shillong", "t1", "Trip 1");
    saveStay(stay("No Price Lodge"), "Shillong", "t1", "Trip 1");
    saveStay(stay("Budget Stay", 1200), "Shillong", "t1", "Trip 1");
    saveStay(stay("Bir Hostel", 600), "Bir", "t2", "Trip 2");
    const groups = groupByCity(listSavedStays());
    expect(groups.map((g) => g.city)).toEqual(["Bir", "Shillong"]); // most recently saved city first
    const shillong = groups[1];
    expect(shillong.stays.map((s) => s.name)).toEqual(["Budget Stay", "Costly Inn", "No Price Lodge"]);
    expect(shillong.cheapestKey).toBe(stayKey("t1", "Shillong", "Budget Stay"));
    expect(groups[0].cheapestKey).toBeNull(); // nothing to compare with
  });

  it("survives broken storage data", () => {
    store.set("tripplanner:stays", "{not json");
    expect(listSavedStays()).toEqual([]);
  });
});
