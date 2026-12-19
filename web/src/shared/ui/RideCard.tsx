import type { Leg } from "@/shared/api/types";
import { duration, inr, inrRange } from "@/shared/lib/format";
import { Icon } from "./Icon";

export const MODE_NAME: Record<Leg["mode"], string> = { train: "Train", flight: "Flight", bus: "Bus", cab: "Cab", ferry: "Ferry", walk: "Change" };

/** "Sirhind Jn (SIR)" → "Sirhind", "Jibhi, Himachal Pradesh" → "Jibhi" */
export const placeName = (s: string) => s.split(",")[0].replace(/ \([A-Z]{2,5}\)$/, "").replace(/ (Jn\.?|Junction)$/, "").trim();

/** One stretch of travel: who runs it, when, how long, the fare, and whether that's live or an estimate. */
export function RideCard({ leg }: { leg: Leg }) {
  const live = /live timetable|checked live/i.test(leg.notes ?? ""), plain = !leg.operator || /^(ordinary|ac_sleeper|sedan|hatchback|suv)$/.test(leg.operator);
  const km = leg.notes?.match(/([\d,]+) km/)?.[1], warn = leg.notes?.split(" · ").filter((n) => n.startsWith("⚠")).join(" ");
  if (leg.mode === "walk") return <p className="a-sm a-mut" style={{ margin: "12px 4px 0" }}><b>{placeName(leg.from_place)}</b> · {leg.notes}</p>;
  return (
    <article className="a-card a-ride">
      <span className={`a-ic ${leg.mode === "flight" ? "flight" : ""}`}><Icon name={leg.mode} size={20} /></span>
      <div><h3>{placeName(leg.from_place)} → {placeName(leg.to_place)}</h3><span className="a-sm a-fnt">{plain ? MODE_NAME[leg.mode] : leg.operator}</span></div>
      <div className="a-p a-num">
        {leg.cost.low_inr === leg.cost.high_inr ? inr(leg.cost.low_inr) : inrRange(leg.cost.low_inr, leg.cost.high_inr)}<br />
        <span className="a-sm a-fnt" style={{ fontWeight: 500 }}>{leg.mode === "cab" ? "per car" : "per person"}</span>
      </div>
      <div className="a-x2 a-num">
        {leg.depart && <b>Departs {leg.depart.slice(-5)}</b>}
        {leg.duration_min ? <span>{duration(leg.duration_min)}</span> : null}
        {km && <span>{km} km</span>}
        <span className={`a-tag ${live ? "ok" : ""}`}>{live ? "● Live timetable" : "○ Estimate"}</span>
        {leg.booking_url && <a href={leg.booking_url} target="_blank" rel="noopener noreferrer">Check &amp; book</a>}
        {warn && <span>{warn}</span>}
      </div>
    </article>
  );
}
