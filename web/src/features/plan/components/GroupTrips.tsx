import type { GroupTrip } from "@/shared/api/types";
import { Badge } from "@/shared/ui/Badge";
import { inr } from "@/shared/lib/format";

export function GroupTrips({ trips, budgetPerPerson }: { trips: GroupTrip[]; budgetPerPerson?: number | null }) {
  if (!trips.length) return <p className="empty">No group departures found for these places right now.</p>;
  return (
    <div>
      <p className="muted small">
        Organised trips you can join solo or as a small group, travelling with other people (strangers who become friends).
        {budgetPerPerson ? ` Your budget works out to ${inr(budgetPerPerson)} per person.` : ""} Prices and dates come from the operators’
        pages, so confirm with them before paying.
      </p>
      <div className="grid">
        {trips.map((t) => (
          <article key={t.url} className="gtrip">
            <div className="stay__top">
              <Badge tone="neutral">{t.operator}</Badge>
              {t.fits_budget === true && <Badge tone="good">Fits budget</Badge>}
              {t.fits_budget === false && <Badge tone="warn">Over budget</Badge>}
            </div>
            <h3>{t.title}</h3>
            <p className="gtrip__facts small">
              {t.price_from_inr ? <strong>from {inr(t.price_from_inr)} pp</strong> : <span className="muted">price on site</span>}
              {t.duration && <span>· {t.duration}</span>}
              {t.departs_from && <span>· from {t.departs_from}</span>}
            </p>
            {t.schedule && <p className="small muted">🗓 {t.schedule}</p>}
            <a className="btn btn--small" href={t.url} target="_blank" rel="noopener noreferrer">
              See trip ↗
            </a>
          </article>
        ))}
      </div>
    </div>
  );
}
