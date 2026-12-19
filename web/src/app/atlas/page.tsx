import type { Metadata } from "next";

import { LatestTrip } from "@/shared/ui/NoTripYet";

export const metadata: Metadata = { title: "Atlas · TripPlanner" };

export default function Page() {
  return <LatestTrip view="/atlas" title="Your atlas" />;
}
