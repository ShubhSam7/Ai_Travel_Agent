import type { Metadata } from "next";

import { SavedStays } from "@/features/saved-stays/components/SavedStays";

export const metadata: Metadata = { title: "Saved Stays · TripPlanner" };

export default function SavedStaysPage() {
  return <SavedStays />;
}
