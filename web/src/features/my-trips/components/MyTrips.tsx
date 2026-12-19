"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { niceDate } from "@/shared/lib/format";
import { forgetTrip, listTrips, type SavedTrip } from "@/shared/lib/myTrips";
import { clearDna, DNA_EVENT, hasDna, loadDna, type TravelerDna } from "@/shared/lib/travelerDna";
import { Icon } from "@/shared/ui/Icon";

const ago = (ms: number) => {
  const m = Math.round((Date.now() - ms) / 60_000);
  if (m < 60) return m <= 1 ? "just now" : `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  return d === 1 ? "yesterday" : `${d} days ago`;
};

/** Trips planned or opened in this browser (no account needed; see shared/lib/myTrips). */
export function MyTrips() {
  const [trips, setTrips] = useState<SavedTrip[] | null>(null); // null until read after mount
  const [dna, setDna] = useState<TravelerDna | null>(null);

  useEffect(() => {
    const load = () => setDna(loadDna());
    load();
    window.addEventListener(DNA_EVENT, load);
    window.addEventListener("storage", load);
    return () => {
      window.removeEventListener(DNA_EVENT, load);
      window.removeEventListener("storage", load);
    };
  }, []);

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
    <div className="trips">
      <header className="planner__intro">
        <h1>My Trips</h1>
        <p className="muted">Trips you&apos;ve planned or opened in this browser. They&apos;re saved on this device only; share a trip&apos;s link to open it elsewhere.</p>
      </header>

      {trips && !trips.length && (
        <div className="card trips__empty">
          <p className="muted">No trips yet.</p>
          <Link href="/" className="btn btn--primary">Plan a trip <Icon name="arrow" size={16} /></Link>
        </div>
      )}

      {trips && trips.length > 0 && (
        <ul className="trips__list">
          {trips.map((t) => (
            <li key={t.slug} className="card trip">
              <Link href={`/p/${t.slug}`} className="trip__link">
                <span className="trip__title">{t.title}</span>
                <span className="trip__meta num">
                  {t.startDate ? niceDate(t.startDate) : "No date"}
                  {t.days ? ` · ${t.days} days` : ""} · {t.travelers} traveller{t.travelers > 1 ? "s" : ""}
                </span>
                <span className="faint small">Saved {ago(t.savedAt)}</span>
              </Link>
              <button type="button" className="icon-btn icon-btn--ghost" aria-label={`Remove ${t.title} from My Trips`}
                      title="Remove from this list (the shared link keeps working)"
                      onClick={() => forgetTrip(t.slug)}>
                <Icon name="close" size={16} />
              </button>
            </li>
          ))}
        </ul>
      )}

      {dna && hasDna(dna) && (
        <section className="card dna" aria-labelledby="dna-title">
          <div>
            <h2 id="dna-title">Your travel preferences</h2>
            <p className="muted small">Saved on this device and used to start your next plans.</p>
            <p className="dna__list">
              {[
                dna.homeCity && `From ${dna.homeCity}`,
                dna.preferredPace && `${dna.preferredPace} pace`,
                dna.budgetStyle && `${dna.budgetStyle} budget`,
                ...dna.transitPreferences,
                ...dna.dislikes.map((d) => `avoids ${d}`),
              ].filter(Boolean).join(" · ")}
            </p>
          </div>
          <button type="button" className="btn btn--ghost btn--small" onClick={clearDna}>Clear saved preferences</button>
        </section>
      )}
    </div>
  );
}
