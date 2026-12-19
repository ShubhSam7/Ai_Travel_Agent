"use client";

import { useEffect, useState } from "react";

/** The plan shown on /p/[slug]. A chat edit makes a new version (new slug); the page, the chat and the URL all
 *  follow it without a reload, so the next edit chains off the new version. */
const EVENT = "tripplanner:active-plan";

export function switchPlan(from: string, slug: string) {
  // The user may have moved to another page while the new version was being planned: leave that page alone.
  if (typeof window === "undefined") return;
  const [, p, at, view] = window.location.pathname.split("/");
  if (p !== "p" || at !== from) return;
  window.history.replaceState(window.history.state, "", `/p/${slug}${view ? `/${view}` : ""}`); // itinerary or atlas, as it was
  window.dispatchEvent(new CustomEvent<string>(EVENT, { detail: slug }));
}

export function useActiveSlug(initial: string): string {
  const [slug, setSlug] = useState(initial);
  useEffect(() => setSlug(initial), [initial]);
  useEffect(() => {
    const on = (e: Event) => setSlug((e as CustomEvent<string>).detail);
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  return slug;
}
