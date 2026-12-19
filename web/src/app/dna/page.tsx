import type { Metadata } from "next";

import { DnaView } from "@/features/dna/components/DnaView";

export const metadata: Metadata = { title: "Traveler DNA · TripPlanner" };

export default function DnaPage() {
  return <DnaView />;
}
