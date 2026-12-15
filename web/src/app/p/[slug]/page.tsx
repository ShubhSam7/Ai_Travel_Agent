import type { Metadata } from "next";

import { ChatLauncher } from "@/features/plan-chat/components/ChatLauncher";
import { PlanView } from "@/features/plan/components/PlanView";
import { fetchPlanForPreview } from "@/shared/api/server";
import { shareSummary } from "@/shared/lib/shareSummary";

type Props = { params: Promise<{ slug: string }> };

/** Link previews for shared plans: "Lalitpur → … → Tawang · 10 days · 3 travellers · ~₹1,06,530". */
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const s = shareSummary(await fetchPlanForPreview(slug));
  return {
    title: `${s.route} · TripPlanner`,
    description: `${s.facts.join(" · ")}${s.facts.length ? ". " : ""}${s.description}`,
    openGraph: { title: s.title, description: s.description, type: "website", url: `/p/${slug}`, siteName: "TripPlanner" },
    twitter: { card: "summary_large_image", title: s.title, description: s.description },
  };
}

export default async function PlanPage({ params }: Props) {
  const { slug } = await params;
  return (
    <>
      <PlanView slug={slug} />
      <ChatLauncher slug={slug} />
    </>
  );
}
