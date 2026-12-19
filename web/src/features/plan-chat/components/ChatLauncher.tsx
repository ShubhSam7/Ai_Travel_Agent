"use client";

import dynamic from "next/dynamic";
import { useState } from "react";

import { useActiveSlug } from "@/shared/lib/activePlan";

// The panel (and its streaming code) loads only when someone opens it, keeping the plan page inside its JS budget.
const ChatPanel = dynamic(() => import("./ChatPanel"), { ssr: false });

export function ChatLauncher({ slug: initialSlug }: { slug: string }) {
  const slug = useActiveSlug(initialSlug); // after a chat edit the conversation continues on the new version
  const [open, setOpen] = useState(false);
  return (
    <>
      {!open && (
        <button type="button" className="chat-fab no-print" onClick={() => setOpen(true)}>
          ✨ Ask about this trip
        </button>
      )}
      {open && <ChatPanel slug={slug} onClose={() => setOpen(false)} />}
    </>
  );
}
