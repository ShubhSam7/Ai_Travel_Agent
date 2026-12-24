import Link from "next/link";

import type { TripPlan } from "@/shared/api/types";
import { blockedReason } from "@/shared/lib/blocked";
import { Icon } from "./Icon";

/** Shown in place of the itinerary when the trip can't be done as asked. */
export function BlockedNotice({ plan, slug }: { plan: TripPlan; slug: string }) {
  return (
    <div className="a-card a-ice" role="alert">
      <div className="a-h"><Icon name="alert" /> This trip doesn’t work yet</div>
      <p>{blockedReason(plan)}. Don’t book anything from this plan.</p>
      <div className="a-row" style={{ marginTop: 12 }}>
        <Link className="a-btn pri" href={`/p/${slug}/atlas#ask`} onClick={() => document.getElementById("ask")?.focus()}>Change this trip</Link>
        <Link className="a-btn" href="/">Plan a new trip</Link>
      </div>
    </div>
  );
}
