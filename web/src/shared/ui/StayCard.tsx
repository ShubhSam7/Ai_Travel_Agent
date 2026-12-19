"use client";

import { useEffect, useState } from "react";

import type { Stay } from "@/shared/api/types";
import { inr } from "@/shared/lib/format";
import { listSavedStays, removeSavedStay, SAVED_STAYS_EVENT, saveStay, stayKey } from "@/shared/lib/savedStays";
import { NoPhoto } from "./PlacePhoto";

const KIND: Record<Stay["kind"], string> = { hotel: "Hotel", hostel: "Hostel", guest_house: "Guest house", homestay: "Homestay", apartment: "Apartment", camp: "Camp" };

/** One recommended stay, with a working save button. `trip` is where it was found. */
export function StayCard({ stay, city, trip, seed }: { stay: Stay; city: string; trip: { slug: string; title: string }; seed?: number }) {
  const key = stayKey(trip.slug, city, stay.name);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    const read = () => setSaved(listSavedStays().some((s) => s.key === key));
    read();
    window.addEventListener(SAVED_STAYS_EVENT, read);
    return () => window.removeEventListener(SAVED_STAYS_EVENT, read);
  }, [key]);
  const p = stay.price_per_night;
  return (
    <article className="a-card a-stayc">
      <NoPhoto text="No property photo yet" seed={seed} />
      <div className="b">
        <div className="a-r"><h3>{stay.name}</h3>{p && <b className="a-num">{inr(Math.round((p.low_inr + p.high_inr) / 20) * 10)}</b>}</div>
        <p className="a-sm a-fnt" style={{ margin: "2px 0 6px" }}>{KIND[stay.kind]} · {city.split(",")[0]}{p ? " · est. per night" : ""}</p>
        {stay.note && <p>{stay.note}</p>}
        <div className="a-row" style={{ marginTop: 12 }}>
          {stay.booking_url && <a className="a-btn s" href={stay.booking_url} target="_blank" rel="noopener noreferrer">View stay</a>}
          <button type="button" className="a-btn s" aria-pressed={saved} onClick={() => (saved ? removeSavedStay(key) : saveStay(stay, city, trip.slug, trip.title))}>
            {saved ? "Saved ✓" : "Save stay"}
          </button>
        </div>
      </div>
    </article>
  );
}
