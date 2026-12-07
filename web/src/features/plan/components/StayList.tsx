import type { Stay } from "@/shared/api/types";
import { Badge } from "@/shared/ui/Badge";
import { inrRange } from "@/shared/lib/format";
import { BOOKING_LABEL, STAY_LABEL } from "../model/display";

export function StayList({ stays, picked, links }: { stays: Stay[]; picked?: string | null; links?: Record<string, string> }) {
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
              </div>
              <h3>{s.name}</h3>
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
