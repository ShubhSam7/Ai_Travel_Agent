"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { listTrips } from "@/shared/lib/myTrips";

/** /atlas and /itinerary without a trip: open the latest one in this browser, or invite to plan the first. */
export function LatestTrip({ view, title }: { view: "" | "/atlas"; title: string }) {
  const router = useRouter(), [none, setNone] = useState(false);
  useEffect(() => {
    const t = listTrips()[0];
    if (t) router.replace(`/p/${t.slug}${view}`);
    else setNone(true);
  }, [router, view]);
  return (
    <div className="a-root a-wrap a-page">
      <header><h1>{title}</h1>{none && <p>You haven’t planned a journey yet. Tell us where you’d like to go, and it will appear here.</p>}</header>
      {none && <Link className="a-btn pri" href="/">Plan your first journey</Link>}
    </div>
  );
}
