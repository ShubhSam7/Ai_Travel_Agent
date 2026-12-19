import type { Metadata } from "next";

import { TripForm } from "@/features/trip-form/components/TripForm";

export const metadata: Metadata = { title: "Build a trip stop by stop · TripPlanner" };

export default function PlanPage() {
  return <div className="a-old"><TripForm /></div>;
}
