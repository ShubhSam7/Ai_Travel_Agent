"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { inr, niceDate } from "@/shared/lib/format";
import { forgetTrip, listTrips, type SavedTrip } from "@/shared/lib/myTrips";
import { Icon } from "@/shared/ui/Icon";
import { PlaceFigure } from "@/shared/ui/PlacePhoto";

const ago = (ms: number) => {
  const m = Math.round((Date.now() - ms) / 60_000);
  if (m < 60) return m <= 1 ? "just now" : `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  return d === 1 ? "yesterday" : `${d} days ago`;
};
const ends = (title: string) => { const p = title.split(" → "); return p.length > 1 ? `${p[0]} to ${p.at(-1)}` : title; };

/** Journeys planned or opened in this browser (no account needed; see shared/lib/myTrips). */
export function MyTrips() {
  const [trips, setTrips] = useState<SavedTrip[] | null>(null); // null until read after mount
  useEffect(() => {
    const load = () => setTrips(listTrips());
    load();
    window.addEventListener("tripplanner:trips", load);
    window.addEventListener("storage", load); // another tab planned a trip
    return () => {
      window.removeEventListener("tripplanner:trips", load);
      window.removeEventListener("storage", load);
    };
  }, []);

  return (
    <div className="a-root a-wrap a-page">
      <header><h1>My Trips</h1><p>Every journey you’ve planned, ready to reopen and change.</p></header>
      <div className="a-trips">
        {trips?.map((t, i) => (
          <article key={t.slug} className="a-trip">
            <Link href={`/p/${t.slug}`} style={{ textDecoration: "none", color: "inherit", display: "block" }}>
              <PlaceFigure place={t.place ?? t.title.split(" → ")[1] ?? t.title} ratio="16 / 9" seed={i} />
              <div>
                <span className="a-lab">{i === 0 ? "Latest" : "Saved"} {ago(t.savedAt)}</span>
                <h3>{ends(t.title)}</h3>
                <p className="a-mut a-num">{[t.startDate && niceDate(t.startDate, { day: "numeric", month: "short", year: "numeric" }), t.days && `${t.days} days`, t.stops && `${t.stops} stop${t.stops > 1 ? "s" : ""}`, `${t.travelers} traveller${t.travelers > 1 ? "s" : ""}`, t.cost && `about ${inr(Math.round(t.cost / 10) * 10)}`].filter(Boolean).join(" · ")}</p>
              </div>
            </Link>
            <button type="button" className="a-del" aria-label={`Remove ${t.title} from My Trips`} title="Remove from this list (its link keeps working)" onClick={() => forgetTrip(t.slug)}><Icon name="close" size={16} /></button>
          </article>
        ))}
        {trips && (
          <Link className="a-trip" href="/" style={{ textDecoration: "none", color: "inherit", display: "grid", alignContent: "center", minHeight: 240 }}>
            <div style={{ textAlign: "center" }}><Icon name="plus" /><h3>{trips.length ? "Plan another journey" : "Plan your first journey"}</h3><p className="a-mut">Your trips stay on this device.</p></div>
          </Link>
        )}
      </div>
    </div>
  );
}
