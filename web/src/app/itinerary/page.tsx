import type { Metadata } from "next";

import { LatestTrip } from "@/shared/ui/NoTripYet";

export const metadata: Metadata = { title: "Itinerary · TripPlanner" };

export default function Page() {
  return <LatestTrip view="" title="Your itinerary" />;
}
