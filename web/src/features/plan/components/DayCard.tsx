import type { DayPlan } from "@/shared/api/types";
import { inr, niceDate } from "@/shared/lib/format";

export function DayCard({ day, note }: { day: DayPlan; note?: string }) {
  return (
    <article className="day">
      <div className="day__num">
        <span>Day</span>
        <strong>{day.day}</strong>
      </div>
      <div className="day__body">
        <header>
          <h3>{day.title}</h3>
          <span className="muted small">{niceDate(day.date)}</span>
        </header>
        {note && <p className="day__note">✨ {note}</p>}
        <ul>
          {day.items.map((it, i) => (
            <li key={i}>{it}</li>
          ))}
        </ul>
        <footer className="muted small">
          {day.stay && <span>🛏 {day.stay}</span>}
          {day.est_cost_inr > 0 && <span>≈ {inr(day.est_cost_inr)}</span>}
        </footer>
      </div>
    </article>
  );
}
