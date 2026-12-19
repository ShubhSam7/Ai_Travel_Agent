"use client";

import type { Pace, TripRequest } from "@/shared/api/types";

/** Cross-trip preferences kept in this browser (no account) and sent with new plans as `traveler_dna`,
 *  so the Travel Brain starts from what it already knows: home city, pace, budget style, likes and dislikes. */
export interface TravelerDna {
  homeCity?: string;
  preferredPace?: Pace;
  budgetStyle?: "shoestring" | "mid-range" | "comfort";
  stayPreference?: string;
  energy?: string;
  transitPreferences: string[];
  dislikes: string[];
  updatedAt: number;
}

export type DnaHint = { kind: "dislike" | "transit" | "pace" | "budget_style" | string; value: string };

const KEY = "tripplanner:dna";
export const DNA_EVENT = "tripplanner:dna";
const MAX_LIST = 8;

const empty = (): TravelerDna => ({ transitPreferences: [], dislikes: [], updatedAt: 0 });

export function loadDna(): TravelerDna {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || "null") as Partial<TravelerDna> | null;
    return raw ? { ...empty(), ...raw, transitPreferences: raw.transitPreferences ?? [], dislikes: raw.dislikes ?? [] } : empty();
  } catch {
    return empty();
  }
}

export const hasDna = (d: TravelerDna) =>
  Boolean(d.homeCity || d.preferredPace || d.budgetStyle || d.stayPreference || d.energy || d.transitPreferences.length || d.dislikes.length);

function save(d: TravelerDna) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...d, updatedAt: Date.now() }));
    window.dispatchEvent(new Event(DNA_EVENT));
  } catch {
    /* storage full or blocked */
  }
}

export function clearDna() {
  try {
    localStorage.removeItem(KEY);
    window.dispatchEvent(new Event(DNA_EVENT));
  } catch {
    /* blocked */
  }
}

const addTo = (list: string[], value: string) => {
  const v = value.trim().slice(0, 80);
  if (!v || list.some((x) => x.toLowerCase() === v.toLowerCase())) return list;
  return [v, ...list].slice(0, MAX_LIST);
};

export function budgetStyle(req: Pick<TripRequest, "budget_inr" | "travelers" | "days">): TravelerDna["budgetStyle"] {
  if (!req.budget_inr) return undefined;
  const perDay = req.budget_inr / Math.max(req.travelers, 1) / Math.max(req.days ?? 3, 1);
  return perDay < 1800 ? "shoestring" : perDay < 5000 ? "mid-range" : "comfort";
}

/** What a submitted trip says about the traveller (deterministic: the form, not a model). */
export function learnFromRequest(d: TravelerDna, req: TripRequest): TravelerDna {
  return {
    ...d,
    homeCity: req.origin?.trim() || d.homeCity,
    preferredPace: req.pace ?? d.preferredPace,
    budgetStyle: budgetStyle(req) ?? d.budgetStyle,
  };
}

/** A lasting preference the trip assistant heard ("I hate overnight buses"). */
export function learnHint(d: TravelerDna, hint: DnaHint): TravelerDna {
  const v = hint.value?.trim();
  if (!v) return d;
  if (hint.kind === "transit") return { ...d, transitPreferences: addTo(d.transitPreferences, v) };
  // An unknown pace or budget word is dropped, never filed as a dislike.
  if (hint.kind === "pace") return ["relaxed", "moderate", "packed"].includes(v) ? { ...d, preferredPace: v as Pace } : d;
  if (hint.kind === "budget_style")
    return ["shoestring", "mid-range", "comfort"].includes(v) ? { ...d, budgetStyle: v as TravelerDna["budgetStyle"] } : d;
  return { ...d, dislikes: addTo(d.dislikes, v) };
}

/** Change saved preferences directly (the Traveler DNA page). */
export function updateDna(change: Partial<Omit<TravelerDna, "updatedAt">>) {
  save({ ...loadDna(), ...change });
}

export function rememberRequest(req: TripRequest) {
  save(learnFromRequest(loadDna(), req));
}

export function rememberHint(hint: DnaHint) {
  save(learnHint(loadDna(), hint));
}

/** The payload for a new plan, or undefined when nothing is saved yet. */
export function dnaPayload(): Record<string, unknown> | undefined {
  const d = loadDna();
  if (!hasDna(d)) return undefined;
  const { updatedAt: _u, ...rest } = d;
  return rest;
}
