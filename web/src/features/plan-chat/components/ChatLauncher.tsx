"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { useActiveSlug } from "@/shared/lib/activePlan";
import { CONTROLS_ID } from "@/shared/ui/AppShell";

// The panel (and its streaming code) loads only when someone opens it, keeping the plan page inside its JS budget.
const ChatPanel = dynamic(() => import("./ChatPanel"), { ssr: false });

export function ChatLauncher({ slug: initialSlug }: { slug: string }) {
  const slug = useActiveSlug(initialSlug); // after a chat edit the conversation continues on the new version
  const [open, setOpen] = useState(false);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  useEffect(() => setBar(document.getElementById(CONTROLS_ID)), []);
  return (
    <>
      {/* In the top bar, not floating over the page, so it never covers the text. */}
      {!open && bar && createPortal(
        <button type="button" onClick={() => setOpen(true)} aria-label="Ask about this trip">
          ✨<span className="a-t"> Ask about this trip</span>
        </button>, bar)}
      {open && <ChatPanel slug={slug} onClose={() => setOpen(false)} />}
    </>
  );
}
