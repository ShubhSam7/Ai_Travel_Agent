import type { WebFind } from "@/shared/api/types";
import { inr } from "@/shared/lib/format";
import { CATEGORY_ICON } from "../model/display";

const INTEREST_LABEL: Record<string, string> = {
  trekking: "Treks", water: "Water sports", beach: "Beaches", nature: "Nature", sightseeing: "Sightseeing",
  culture: "Culture", adventure: "Adventure", food: "Food",
};
const ICON_KEY: Record<string, string> = { trekking: "trek", beach: "water" };

export function WebFinds({ finds }: { finds: WebFind[] }) {
  if (!finds.length) return null;
  const groups = finds.reduce<Record<string, WebFind[]>>((acc, f) => ((acc[f.interest] ??= []).push(f), acc), {});
  return (
    <div className="webfinds">
      <h3 className="todo__cat">Guides & operators from the web</h3>
      <div className="todo">
        {Object.entries(groups).map(([interest, items]) => (
          <div key={interest}>
            <h4 className="small">
              {CATEGORY_ICON[ICON_KEY[interest] ?? interest] ?? "🔎"} {INTEREST_LABEL[interest] ?? interest}
            </h4>
            <ul>
              {items.map((f) => (
                <li key={f.url}>
                  <a href={f.url} target="_blank" rel="noopener noreferrer">{f.title}</a>
                  {f.price_from_inr ? <span className="small"> · from {inr(f.price_from_inr)}</span> : null}
                  {f.snippet && <div className="muted small clamp2">{f.snippet}</div>}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}
