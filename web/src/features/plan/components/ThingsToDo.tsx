import type { Activity } from "@/shared/api/types";
import { inrRange } from "@/shared/lib/format";
import { CATEGORY_ICON } from "../model/display";

export function ThingsToDo({ activities }: { activities: Activity[] }) {
  if (!activities.length) return <p className="empty">No attractions found nearby.</p>;
  const groups = activities.reduce<Record<string, Activity[]>>((acc, a) => {
    (acc[a.category] ??= []).push(a);
    return acc;
  }, {});
  return (
    <div className="todo">
      {Object.entries(groups).map(([cat, items]) => (
        <div key={cat}>
          <h3 className="todo__cat">
            {CATEGORY_ICON[cat] ?? "📍"} {cat[0].toUpperCase() + cat.slice(1)}
          </h3>
          <ul>
            {items.map((a) => (
              <li key={a.name} className={a.season_ok ? "" : "closed"} title={a.season_note ?? undefined}>
                {a.source_url ? (
                  <a href={a.source_url} target="_blank" rel="noopener noreferrer">{a.name}</a>
                ) : (
                  a.name
                )}
                <span className="muted small"> {a.distance_km} km</span>
                {a.cost && a.cost.high_inr > 0 && (
                  <span className="muted small num"> · {inrRange(a.cost.low_inr, a.cost.high_inr)} pp</span>
                )}
                {!a.season_ok && <span className="small warn-text"> · closed this season</span>}
                {a.season_ok && a.season_note && <span className="todo__note faint small">{a.season_note}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
