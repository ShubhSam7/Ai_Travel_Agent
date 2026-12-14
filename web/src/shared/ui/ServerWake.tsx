"use client";

import { useEffect, useState } from "react";

import { API_BASE } from "@/shared/api/client";

type State = "ok" | "waking" | "down";

/**
 * Free hosting puts the API to sleep when idle; the first request then takes 30-60 s while it boots.
 * Ping /health on load and, if it hasn't answered within 2.5 s, say so instead of looking stuck.
 */
export function ServerWake() {
  const [state, setState] = useState<State>("ok");

  useEffect(() => {
    let done = false;
    const slow = setTimeout(() => !done && setState("waking"), 2500);
    const started = Date.now();

    async function ping(): Promise<void> {
      try {
        const r = await fetch(`${API_BASE}/health`, { cache: "no-store" });
        if (r.ok) {
          done = true;
          setState("ok");
          return;
        }
      } catch {
        /* not up yet (or the host returned an error page while booting) */
      }
      if (done) return;
      if (Date.now() - started > 120_000) {
        setState("down");
        return;
      }
      await new Promise((res) => setTimeout(res, 4000));
      return ping();
    }

    void ping();
    return () => {
      done = true;
      clearTimeout(slow);
    };
  }, []);

  if (state === "ok") return null;
  return (
    <div className={`wake wake--${state}`} role="status" aria-live="polite">
      {state === "waking" ? (
        <>
          <span className="spinner" aria-hidden />
          <span>
            <strong>Waking up the planner server…</strong> It sleeps when nobody is using it; the first request can take up to a minute.
          </span>
        </>
      ) : (
        <span>
          <strong>Can&apos;t reach the planner server.</strong> It may be down for a moment. Try reloading the page.
        </span>
      )}
    </div>
  );
}
