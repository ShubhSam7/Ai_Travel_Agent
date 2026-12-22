"use client";

import Link from "next/link";
import { useState } from "react";

/** Share the trip's link (the phone's share sheet when there is one, else the clipboard), or save it as a PDF:
 *  handwritten travel notes with photos, which open the print dialog once the photos have loaded. */
export function ShareButtons({ slug, title }: { slug: string; title: string }) {
  const [copied, setCopied] = useState(false);
  async function share() {
    const url = `${window.location.origin}/p/${slug}`;
    if (navigator.share && window.matchMedia("(pointer: coarse)").matches) {
      try {
        await navigator.share({ title, url });
        return;
      } catch (e) {
        if ((e as Error).name === "AbortError") return; // closed the sheet
      }
    }
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      window.prompt("Copy this link", url);
    }
  }
  return (
    <>
      <button type="button" className="a-btn" onClick={share}>{copied ? "Link copied ✓" : "Share trip"}</button>
      <Link className="a-btn" href={`/p/${slug}/notes?print=1`}>Save PDF</Link>
    </>
  );
}
