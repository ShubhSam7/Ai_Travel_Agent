import type { Activity } from "@/shared/api/types";
import { CATEGORY_ICON } from "../model/display";

export function ThingsToDo({ activities }: { activities: Activity[] }) {
  if (!activities.length) return <p className="empty">No attractions found nearby on OpenStreetMap.</p>;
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
                {!a.season_ok && <span className="small warn-text"> · closed this season</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
