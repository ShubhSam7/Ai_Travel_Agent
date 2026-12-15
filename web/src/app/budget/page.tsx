import type { Metadata } from "next";

import { BudgetView } from "@/features/budget/components/BudgetView";

export const metadata: Metadata = { title: "Budget · TripPlanner" };

export default function BudgetPage() {
  return <BudgetView />;
}
