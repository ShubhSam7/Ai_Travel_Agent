import { PlanView } from "@/features/plan/components/PlanView";

export default async function PlanPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return <PlanView slug={slug} />;
}
