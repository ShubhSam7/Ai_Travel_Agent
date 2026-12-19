"use client";

import { useEffect, useState } from "react";

import type { Stay } from "@/shared/api/types";
import { Badge } from "@/shared/ui/Badge";
import { Icon } from "@/shared/ui/Icon";
import { inrRange } from "@/shared/lib/format";
import { listSavedStays, removeSavedStay, SAVED_STAYS_EVENT, saveStay, stayKey } from "@/shared/lib/savedStays";
import { BOOKING_LABEL, STAY_LABEL } from "../model/display";

/** Where a stay list belongs, so its stays can be saved to Saved Stays. */
export interface SaveContext {
  slug: string;
  tripTitle: string;
  city: string;
}

/** Keys of saved stays, kept in step with other tabs and other lists on the page. */
function useSavedKeys(): Set<string> {
  const [keys, setKeys] = useState<Set<string>>(new Set());
  useEffect(() => {
    const load = () => setKeys(new Set(listSavedStays().map((s) => s.key)));
    load();
    window.addEventListener(SAVED_STAYS_EVENT, load);
    window.addEventListener("storage", load);
    return () => {
      window.removeEventListener(SAVED_STAYS_EVENT, load);
      window.removeEventListener("storage", load);
    };
  }, []);
  return keys;
}

export function StayList({ stays, picked, links, save }: {
  stays: Stay[];
  picked?: string | null;
  links?: Record<string, string>;
  save?: SaveContext;
}) {
  const saved = useSavedKeys();
  return (
    <div>
      {links && (
        <div className="linkrow">
          <span className="muted small">Live prices for your dates:</span>
          {Object.entries(links).map(([k, url]) => (
            <a key={k} className="btn btn--small" href={url} target="_blank" rel="noopener noreferrer">
              {BOOKING_LABEL[k] ?? k} ↗
            </a>
          ))}
        </div>
      )}
      {stays.length === 0 ? (
        <p className="empty">No stays found on OpenStreetMap here — use the links above.</p>
      ) : (
        <div className="grid">
          {stays.map((s) => (
            <article key={s.name + s.source} className={`stay${s.name === picked ? " stay--picked" : ""}`}>
              <div className="stay__top">
                <Badge tone={s.kind === "homestay" || s.kind === "hostel" ? "accent" : "neutral"}>{STAY_LABEL[s.kind]}</Badge>
                {s.name === picked && <Badge tone="good">In your plan</Badge>}
                {save && (() => {
                  const key = stayKey(save.slug, save.city, s.name);
                  const on = saved.has(key);
                  return (
                    <button type="button" className={`savebtn${on ? " savebtn--on" : ""}`} aria-pressed={on}
                            aria-label={on ? `Remove ${s.name} from Saved Stays` : `Save ${s.name}`}
                            onClick={() => (on ? removeSavedStay(key) : saveStay(s, save.city, save.slug, save.tripTitle))}>
                      <Icon name={on ? "check" : "plus"} size={14} /> {on ? "Saved" : "Save"}
                    </button>
                  );
                })()}
              </div>
              <h3>{s.name}</h3>
              {s.note && <p className="stay__note small">{s.note}</p>}
              {s.price_per_night && (
                <p>
                  <strong>{inrRange(s.price_per_night.low_inr, s.price_per_night.high_inr)}</strong>
                  <span className="muted small"> / {s.kind === "hostel" ? "bed" : "room"} / night (est.)</span>
                </p>
              )}
              {s.booking_url && (
                <a className="small" href={s.booking_url} target="_blank" rel="noopener noreferrer">
                  {s.booking_url.includes("google.com/search") ? "Search reviews ↗" : "Website ↗"}
                </a>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
