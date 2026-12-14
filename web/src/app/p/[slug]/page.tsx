import { PlanView } from "@/features/plan/components/PlanView";
import { ChatLauncher } from "@/features/plan-chat/components/ChatLauncher";

export default async function PlanPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return (
    <>
      <PlanView slug={slug} />
      <ChatLauncher slug={slug} />
    </>
  );
}
