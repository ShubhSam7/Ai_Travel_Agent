import type { StopPlan } from "@/shared/api/types";
import { Badge } from "@/shared/ui/Badge";
import { MONTHS, niceDate } from "@/shared/lib/format";
import { seasonTone } from "../model/display";
import { MetroDetail } from "./MetroBadge";
import { SocialTips } from "./SocialTips";
import { StayList } from "./StayList";
import { ThingsToDo } from "./ThingsToDo";
import { WebFinds } from "./WebFinds";

export function StopSection({ stop, index, multi, save }: {
  stop: StopPlan;
  index: number;
  multi: boolean;
  save?: { slug: string; tripTitle: string };
}) {
  const short = stop.name.split(",")[0];
  return (
    <section id={`stop-${index + 1}`} className="section stop">
      <header className="stop__head">
        {multi && <span className="stop__num">{index + 1}</span>}
        <div>
          <h2>{stop.name}</h2>
          <p className="muted small">
            {stop.nights} night{stop.nights === 1 ? "" : "s"}
            {stop.arrive ? ` · arrive ${niceDate(stop.arrive)}` : ""}
          </p>
        </div>
        {stop.season && (
          <Badge tone={seasonTone(stop.season)}>
            {MONTHS[stop.season.month - 1]}: {stop.season.label} · {stop.season.score}/10
          </Badge>
        )}
      </header>

      {stop.season && stop.season.reasons.length > 0 && (
        <p className="season-why small">
          {stop.season.reasons.join(" · ")}
          {stop.season.avg_max_c != null && (
            <span className="muted"> · typical {Math.round(stop.season.avg_min_c ?? 0)}–{Math.round(stop.season.avg_max_c)}°C, {Math.round(stop.season.avg_rain_mm ?? 0)} mm rain</span>
          )}
        </p>
      )}
      <MetroDetail metro={stop.metro} />

      {(stop.activities.length > 0 || stop.web_finds.length > 0) && <h3 className="sub">Things to do around {short}</h3>}
      <ThingsToDo activities={stop.activities} />
      <WebFinds finds={stop.web_finds} />

      {stop.insights.length > 0 && <h3 className="sub">What travellers say</h3>}
      <SocialTips insights={stop.insights} />

      {(stop.stays.length > 0 || stop.booking_links) && <>
        <h3 className="sub">Where to stay in {short}</h3>
        <StayList stays={stop.stays} picked={stop.stay_pick} links={stop.booking_links} save={save && { ...save, city: stop.name }} />
      </>}
    </section>
  );
}
