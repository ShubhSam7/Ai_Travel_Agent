"use client";

import Link from "next/link";

import type { PlanRecord, ProgressEvent } from "@/shared/api/types";
import { AGENT_LABEL, stepStates, thoughts } from "@/shared/lib/steps";
import { PHOTOS } from "@/shared/lib/photoCredits";

/** While a trip is being planned: what each agent is thinking, and how far along the checks are. Or why it failed. */
export function Shaping({ slug, record, events }: { slug: string; record: PlanRecord; events: ProgressEvent[] }) {
  const { steps, total } = stepStates(events), done = steps.filter((s) => s.status !== "running" && s.status !== "pending").length, now = steps.find((s) => s.status === "running");
  const failed = record.status === "failed";
  return (
    <div className="a-hero">
      <div className="a-ph" style={{ backgroundImage: `url(${PHOTOS.hero.src})` }} />
      <div className="a-ob">
        <div className="a-step">
          <h2>{failed ? "We couldn't plan this one" : "Shaping your journey"}</h2>
          {failed ? (
            <>
              <p>{record.error ?? "Something went wrong along the way."}</p>
              <Link className="a-btn pri" href={`/plan?from=${encodeURIComponent(slug)}`}>Edit and try again</Link>
            </>
          ) : (
            <>
              <p>Checking trains, roads, weather and stays. This usually takes under a minute.</p>
              <div className="a-think a-glass" aria-live="polite">
                {thoughts(events).map((t) => <div key={t.i} className={t.agent === "critic" ? "a-critic" : ""}><b>{AGENT_LABEL[t.agent]}</b><span>{t.text}</span></div>)}
                <p className="a-sm a-fnt"><span className="a-spin" />{now ? `${now.label}…` : "Getting started…"}{total ? ` ${done} of ${total}` : ""}</p>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
