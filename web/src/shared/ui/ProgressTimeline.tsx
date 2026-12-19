"use client";

import { useEffect, useState } from "react";

import type { ProgressEvent } from "@/shared/api/types";
import { AGENT_LABEL, stepStates, thoughts } from "@/shared/lib/steps";

const ICON = { pending: "○", running: "", done: "✓", warn: "!", error: "✕" } as const;

export function ProgressTimeline({ events, live }: { events: ProgressEvent[]; live: boolean }) {
  const { steps, total } = stepStates(events);
  const feed = thoughts(events);
  const startedAt = events[0]?.t;
  const [now, setNow] = useState(() => Date.now() / 1000);

  useEffect(() => {
    if (!live) return;
    const id = setInterval(() => setNow(Date.now() / 1000), 500);
    return () => clearInterval(id);
  }, [live]);

  const doneCount = steps.filter((s) => s.status !== "running" && s.status !== "pending").length;
  const elapsed = startedAt ? Math.max(0, Math.round((live ? now : events[events.length - 1].t) - startedAt)) : 0;
  // Running steps first while live, so what's happening now is always visible
  const shown = live ? [...steps].sort((a, b) => Number(b.status === "running") - Number(a.status === "running")) : steps;
  const running = steps.find((s) => s.status === "running");

  const list = (
    <ol>
      {shown.map((s) => (
        <li key={s.key} className={`step step--${s.status}`}>
          <span className="step__icon">{s.status === "running" ? <span className="spinner" /> : ICON[s.status]}</span>
          <span className="step__body">
            <span className="step__label">{s.label}</span>
            {s.message && <span className="step__msg">{s.message}</span>}
          </span>
          {s.seconds !== undefined && <span className="step__time muted">{s.seconds.toFixed(1)}s</span>}
        </li>
      ))}
    </ol>
  );

  return (
    <div className="timeline" aria-live="polite">
      <div className="timeline__head">
        <strong>{live ? "Planning your trip…" : "How this plan was made"}</strong>
        <span className="muted">
          {doneCount}/{total || "…"} steps · {elapsed}s
        </span>
      </div>
      <div className="progress" role="progressbar" aria-valuenow={doneCount} aria-valuemax={total}>
        <div style={{ width: `${total ? (doneCount / total) * 100 : 5}%` }} />
      </div>

      {feed.length > 0 ? (
        <>
          <ol className="thoughts">
            {feed.map((t) => (
              <li key={t.i} className={`thought thought--${t.agent}`}>
                <span className={`agent agent--${t.agent}`}>{AGENT_LABEL[t.agent]}</span>
                <span className="thought__text">{t.text}</span>
              </li>
            ))}
            {live && running && (
              <li className="thought thought--live">
                <span className="spinner" aria-hidden />
                <span className="thought__text muted">{running.label}…</span>
              </li>
            )}
          </ol>
          <details className="timeline__steps">
            <summary>
              {steps.length} technical step{steps.length === 1 ? "" : "s"}
              {live ? ` · ${doneCount} done` : ""}
            </summary>
            {list}
          </details>
        </>
      ) : (
        list
      )}

      {live && elapsed > 20 && (
        <p className="muted small">
          We’re reading maps, timetables, Reddit, Instagram and X for every stop. A first search for a place can take a minute, but repeats are instant.
        </p>
      )}
    </div>
  );
}
