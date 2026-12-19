"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { inr } from "@/shared/lib/format";
import { groupByCity, listSavedStays, removeSavedStay, SAVED_STAYS_EVENT, type SavedStay } from "@/shared/lib/savedStays";
import { NoPhoto } from "@/shared/ui/PlacePhoto";

const KIND: Record<string, string> = { hotel: "Hotel", hostel: "Hostel", homestay: "Homestay", guest_house: "Guest house", apartment: "Apartment", camp: "Camp" };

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

  return (
    <div className="a-root a-wrap a-page">
      <header><h1>Saved Stays</h1><p>Places you liked, kept for later on this device.</p></header>
      {stays && !stays.length && <><p className="a-mut" style={{ marginBottom: 18 }}>No saved stays yet. Open a trip and press “Save stay” on any place you like.</p><Link href="/trips" className="a-btn pri">Go to My Trips</Link></>}
      {(stays ? groupByCity(stays) : []).map((g, gi) => (
        <section key={g.city} style={{ marginBottom: 44 }} aria-label={g.city}>
          <div className="a-sec"><h2>{g.city.split(",")[0]}</h2><span className="a-sm a-fnt">{g.stays.length} saved</span></div>
          <div className="a-figs">
            {g.stays.map((s, i) => (
              <article key={s.key} className="a-card a-stayc" style={{ margin: 0 }}>
                <NoPhoto text="No property photo yet" seed={gi + i} />
                <div className="b">
                  <div className="a-r"><h3>{s.name}</h3>{s.perNight && <b className="a-num">{inr(Math.round((s.perNight.low_inr + s.perNight.high_inr) / 20) * 10)}</b>}</div>
                  <p className="a-sm a-fnt" style={{ margin: "2px 0 8px" }}>{KIND[s.kind] ?? s.kind}{s.perNight ? " · est. per night" : " · price on site"}</p>
                  <p>From <Link href={`/p/${s.tripSlug}`}>{s.tripTitle}</Link></p>
                  {s.key === g.cheapestKey && <p style={{ marginTop: 8 }}><span className="a-tag ok">Lowest price here</span></p>}
                  <div className="a-row" style={{ marginTop: 12 }}>
                    {s.bookingUrl && <a className="a-btn s" href={s.bookingUrl} target="_blank" rel="noopener noreferrer">View stay</a>}
                    <button type="button" className="a-btn s" onClick={() => removeSavedStay(s.key)}>Remove</button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
