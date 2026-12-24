import type { TripPlan } from "@/shared/api/types";

/** Why the final check stopped this plan, or null when it can be followed. */
export const blockedReason = (plan: Pick<TripPlan, "review"> | null | undefined): string | null =>
  plan?.review?.status === "blocked" ? plan.review.summary : null;
