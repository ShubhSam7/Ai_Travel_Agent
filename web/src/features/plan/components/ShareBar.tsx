"use client";

import { useEffect, useState } from "react";

export function ShareBar({ slug }: { slug: string }) {
  const [copied, setCopied] = useState(false);
  // window only exists in the browser: start with the relative path (same on server and client), then upgrade.
  const [url, setUrl] = useState(`/p/${slug}`);
  useEffect(() => setUrl(`${window.location.origin}/p/${slug}`), [slug]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      window.prompt("Copy this link", url);
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  async function share() {
    if (navigator.share) {
      try {
        await navigator.share({ title: "Trip plan", url });
        return;
      } catch {
        /* user cancelled */
      }
    }
    copy();
  }

  return (
    <div className="share no-print">
      <code className="share__url">{url.replace(/^https?:\/\//, "")}</code>
      <button className="btn btn--small" onClick={copy}>{copied ? "Copied ✓" : "Copy link"}</button>
      <button className="btn btn--small" onClick={share}>Share</button>
      <button className="btn btn--small" onClick={() => window.print()}>Save PDF</button>
    </div>
  );
}
