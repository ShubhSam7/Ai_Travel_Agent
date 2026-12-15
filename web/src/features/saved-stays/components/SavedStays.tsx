"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { inrRange } from "@/shared/lib/format";
import { groupByCity, listSavedStays, removeSavedStay, SAVED_STAYS_EVENT, type SavedStay } from "@/shared/lib/savedStays";
import { Icon } from "@/shared/ui/Icon";

const KIND: Record<string, string> = {
  hotel: "Hotel", hostel: "Hostel", homestay: "Homestay", guest_house: "Guest house", apartment: "Apartment", camp: "Camp",
};

/** Stays saved from any plan in this browser, grouped by city, cheapest nightly rate first. */
export function SavedStays() {
  const [stays, setStays] = useState<SavedStay[] | null>(null);

  useEffect(() => {
    const load = () => setStays(listSavedStays());
    load();
    window.addEventListener(SAVED_STAYS_EVENT, load);
    window.addEventListener("storage", load);
    return () => {
      window.removeEventListener(SAVED_STAYS_EVENT, load);
      window.removeEventListener("storage", load);
    };
  }, []);

  const groups = stays ? groupByCity(stays) : [];

  return (
    <div className="trips">
      <header className="planner__intro">
        <h1>Saved Stays</h1>
        <p className="muted">Stays you saved from your trips, grouped by city with the cheapest nightly rate first. Saved on this device only.</p>
      </header>

      {stays && !stays.length && (
        <div className="card trips__empty">
          <p className="muted">No saved stays yet. Open a trip and press <strong>Save</strong> on any stay.</p>
          <Link href="/trips" className="btn btn--primary">Go to My Trips <Icon name="arrow" size={16} /></Link>
        </div>
      )}

      {groups.map((g) => (
        <section key={g.city} className="card" aria-labelledby={`city-${g.city}`}>
          <div className="card__head">
            <h2 id={`city-${g.city}`}>{g.city.split(",")[0]}</h2>
            <span className="faint small">{g.stays.length} saved</span>
          </div>
          <ul className="saved">
            {g.stays.map((s) => (
              <li key={s.key} className="saved__row">
                <div className="saved__main">
                  <span className="saved__name">
                    {s.name}
                    {s.key === g.cheapestKey && <span className="pill pill--good">Cheapest</span>}
                  </span>
                  <span className="faint small">
                    {KIND[s.kind] ?? s.kind} · from <Link href={`/p/${s.tripSlug}`}>{s.tripTitle}</Link>
                  </span>
                </div>
                <span className="num saved__price">
                  {s.perNight ? <>{inrRange(s.perNight.low_inr, s.perNight.high_inr)}<span className="faint small"> / night</span></> : <span className="faint small">price on site</span>}
                </span>
                {s.bookingUrl && (
                  <a className="btn btn--small" href={s.bookingUrl} target="_blank" rel="noopener noreferrer">View ↗</a>
                )}
                <button type="button" className="icon-btn icon-btn--ghost" aria-label={`Remove ${s.name}`} onClick={() => removeSavedStay(s.key)}>
                  <Icon name="close" size={16} />
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
