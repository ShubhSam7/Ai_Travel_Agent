import type { Metadata } from "next";

import { MyTrips } from "@/features/my-trips/components/MyTrips";

export const metadata: Metadata = { title: "My Trips · TripPlanner" };

export default function TripsPage() {
  return <MyTrips />;
}
