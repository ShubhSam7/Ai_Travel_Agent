import type { DayPlan, RouteOption } from "@/shared/api/types";
import { inr } from "@/shared/lib/format";
import { PlaceFigure } from "@/shared/ui/PlacePhoto";
import { RideCard } from "@/shared/ui/RideCard";

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
function longDate(iso?: string | null) {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return ` · ${WEEKDAYS[new Date(y, m - 1, d).getDay()]}, ${d} ${MONTHS[m - 1]}`;
}

/** One day of the trip. On travel days it carries the rides, and a photo of the place being reached. */
export function DayCard({ day, note, people, route, title, photo }: { day: DayPlan; note?: string; people: number; route?: RouteOption; title: string; photo?: string }) {
  const items = route ? day.items.filter((x) => !/^(Train|Bus|Cab|Flight|Ferry|Walk):/.test(x)) : day.items;
  return (
    <section className="a-day" id={`day-${day.day}`}>
      <div className="a-dh">
        <span className="a-lab a-num">Day {String(day.day).padStart(2, "0")}{longDate(day.date)}</span>
        {day.est_cost_inr > 0 && <span className="a-num a-sm a-mut">about {inr(day.est_cost_inr)}{people > 1 ? ` for ${people}` : ""}</span>}
      </div>
      <h2>{title}</h2>
      {note && <p className="a-note">{note}</p>}
      {photo && <figure className="a-fig" style={{ margin: "0 0 20px" }}><PlaceFigure place={photo} ratio="21 / 9" seed={day.day} caption /></figure>}
      {route && <div style={{ marginBottom: 20 }}>{route.legs.map((l, i) => <RideCard key={i} leg={l} />)}</div>}
      {items.length > 0 && <ul className="a-tl">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>}
    </section>
  );
}
