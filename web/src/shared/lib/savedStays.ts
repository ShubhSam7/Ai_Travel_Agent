"use client";

import type { CostBand, Stay } from "@/shared/api/types";

/** Stays bookmarked from any plan, kept in this browser (no account), like My Trips. */
export interface SavedStay {
  key: string; // tripSlug|city|name
  name: string;
  kind: Stay["kind"];
  city: string; // "Shillong, Meghalaya"
  tripSlug: string;
  tripTitle: string;
  perNight: CostBand | null;
  bookingUrl: string | null;
  savedAt: number;
}

const KEY = "tripplanner:stays";
const EVENT = "tripplanner:stays";

export const stayKey = (tripSlug: string, city: string, name: string) => `${tripSlug}|${city}|${name}`;

export function listSavedStays(): SavedStay[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) || "[]") as SavedStay[];
  } catch {
    return [];
  }
}

function write(stays: SavedStay[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(stays.slice(0, 200)));
    window.dispatchEvent(new Event(EVENT));
  } catch {
    /* storage full or blocked */
  }
}

export function saveStay(stay: Stay, city: string, tripSlug: string, tripTitle: string): SavedStay {
  const saved: SavedStay = {
    key: stayKey(tripSlug, city, stay.name), name: stay.name, kind: stay.kind, city, tripSlug, tripTitle,
    perNight: stay.price_per_night ?? null, bookingUrl: stay.booking_url ?? null, savedAt: Date.now(),
  };
  write([saved, ...listSavedStays().filter((s) => s.key !== saved.key)]);
  return saved;
}

export function removeSavedStay(key: string) {
  write(listSavedStays().filter((s) => s.key !== key));
}

export const SAVED_STAYS_EVENT = EVENT;

export interface CityGroup {
  city: string;
  stays: SavedStay[]; // cheapest per night first; unknown prices last
  cheapestKey: string | null;
}

/** Saved stays grouped by city (newest-saved city first), cheapest nightly rate first within a city. */
export function groupByCity(stays: SavedStay[]): CityGroup[] {
  const order: string[] = [];
  const byCity = new Map<string, SavedStay[]>();
  for (const s of [...stays].sort((a, b) => b.savedAt - a.savedAt)) {
    if (!byCity.has(s.city)) {
      byCity.set(s.city, []);
      order.push(s.city);
    }
    byCity.get(s.city)!.push(s);
  }
  return order.map((city) => {
    const list = [...byCity.get(city)!].sort((a, b) => (a.perNight?.low_inr ?? Infinity) - (b.perNight?.low_inr ?? Infinity));
    const priced = list.filter((s) => s.perNight);
    return { city, stays: list, cheapestKey: priced.length > 1 ? priced[0].key : null };
  });
}
