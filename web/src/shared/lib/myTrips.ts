"use client";

import type { TripRequest } from "@/shared/api/types";

/** Trips this browser has planned or opened, newest first. No accounts: it lives in localStorage. */
export interface SavedTrip {
  slug: string;
  title: string; // "Lalitpur → Kasol → Dharamshala"
  startDate: string | null;
  days: number | null;
  travelers: number;
  savedAt: number; // ms
}

const KEY = "tripplanner:trips";
const MAX = 50;

export function listTrips(): SavedTrip[] {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as SavedTrip[]) : [];
  } catch {
    return [];
  }
}

function write(trips: SavedTrip[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(trips.slice(0, MAX)));
    window.dispatchEvent(new Event("tripplanner:trips"));
  } catch {
    /* storage full or blocked: the trip still works, it just isn't listed */
  }
}

export function rememberTrip(slug: string, req: TripRequest) {
  const stops = req.stops?.length ? req.stops.map((s) => s.place) : req.destination ? [req.destination] : [];
  const short = (p: string) => p.split(",")[0].trim();
  const trip: SavedTrip = {
    slug,
    title: [req.origin, ...stops].map(short).join(" → "),
    startDate: req.start_date ?? null,
    days: req.days ?? null,
    travelers: req.travelers,
    savedAt: Date.now(),
  };
  write([trip, ...listTrips().filter((t) => t.slug !== slug)]);
}

export function forgetTrip(slug: string) {
  write(listTrips().filter((t) => t.slug !== slug));
}

/** A plan opened from a link: list it if it isn't already (without moving a known trip to the top). */
export function ensureTrip(slug: string, req: TripRequest) {
  if (!listTrips().some((t) => t.slug === slug)) rememberTrip(slug, req);
}
