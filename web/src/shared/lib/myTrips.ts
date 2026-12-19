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
  place?: string; // first stop, "Jibhi, Himachal Pradesh": whose photo the card shows
  stops?: number;
  cost?: number | null; // typical group cost, once planned
}

/** What a finished plan adds to its card. */
export interface TripFacts { place?: string; stops?: number; cost?: number | null; days?: number | null }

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

function titleOf(req: TripRequest): string {
  const stops = req.stops?.length ? req.stops.map((s) => s.place) : req.destination ? [req.destination] : [];
  if (!stops.length) return `A journey from ${req.origin.split(",")[0].trim()}`; // the planner is still choosing where
  return [req.origin, ...stops].map((p) => p.split(",")[0].trim()).join(" → ");
}

export function rememberTrip(slug: string, req: TripRequest) {
  const trip: SavedTrip = {
    slug,
    title: titleOf(req),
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

/** A plan opened from a link: list it if it isn't already (without moving a known trip to the top). A trip saved
 *  before the planner chose its route gets its real title. */
export function ensureTrip(slug: string, req: TripRequest, facts: TripFacts = {}) {
  const trips = listTrips();
  const known = trips.find((t) => t.slug === slug);
  if (!known) rememberTrip(slug, req);
  const next = { ...(known ?? listTrips().find((t) => t.slug === slug)), title: titleOf(req), ...facts } as SavedTrip;
  if (known && JSON.stringify(next) === JSON.stringify(known)) return; // nothing new: don't wake other tabs
  write(listTrips().map((t) => (t.slug === slug ? next : t)));
}
