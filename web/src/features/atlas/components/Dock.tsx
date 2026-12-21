"use client";

import { useEffect, useRef, useState } from "react";

import { sendChat, type ChatEvent } from "@/shared/api/chat";
import type { TripPlan } from "@/shared/api/types";
import { switchPlan } from "@/shared/lib/activePlan";
import { inr } from "@/shared/lib/format";
import { AGENT_LABEL } from "@/shared/lib/steps";
import { rememberHint } from "@/shared/lib/travelerDna";
import { Icon } from "@/shared/ui/Icon";
import { suggestions } from "../model/nodes";

interface Say { question: string; text: string; tool?: string; summary?: string; thoughts: { who: string; text: string }[]; result?: string; error?: string }
const mid = (p: TripPlan) => (p.total_cost ? (p.total_cost.low_inr + p.total_cost.high_inr) / 2 : null);

/** Ask about the trip or change it. Changes are planned for real, as a new version; the map follows. */
export function Dock({ slug, plan }: { slug: string; plan: TripPlan }) {
  const [draft, setDraft] = useState(""), [busy, setBusy] = useState(false), [say, setSay] = useState<Say | null>(null);
  const box = useRef<HTMLDivElement>(null), input = useRef<HTMLInputElement>(null), abort = useRef<AbortController | null>(null), planning = useRef(false);
  useEffect(() => { box.current?.scrollTo(0, 1e5); }, [say]);
  // Leaving the page stops an answer, but a change being planned still finishes as its own version.
  useEffect(() => () => { if (!planning.current) abort.current?.abort(); }, []);
  useEffect(() => { if (window.location.hash === "#ask") input.current?.focus(); }, []);

  async function send(message: string) {
    const q = message.trim();
    if (!q || busy) return;
    const before = mid(plan);
    let settled = false;
    setDraft("");
    setBusy(true);
    setSay({ question: q, text: "", thoughts: [] });
    const up = (f: (s: Say) => Say) => setSay((s) => s && f(s));
    abort.current = new AbortController();
    try {
      await sendChat(slug, q, (ev: ChatEvent) => {
        if (ev.type === "token") up((s) => ({ ...s, text: s.text + ev.text, tool: undefined }));
        else if (ev.type === "tool") up((s) => ({ ...s, tool: ev.label }));
        else if (ev.type === "dna_hint") rememberHint(ev);
        else if (ev.type === "done") { settled = true; up((s) => ({ ...s, text: ev.content, tool: undefined })); }
        else if (ev.type === "replanning") { planning.current = true; up((s) => ({ ...s, summary: ev.summary })); }
        else if (ev.type === "agent_thought" || ev.type === "critic_check") up((s) => ({ ...s, thoughts: [...s.thoughts, { who: AGENT_LABEL[ev.agent] ?? ev.agent, text: ev.message }].slice(-4) }));
        else if (ev.type === "plan_updated") {
          const unmet = ((ev.plan as TripPlan).warnings ?? []).find((w) => w.startsWith("You asked for"));
          if (unmet) { settled = true; up((s) => ({ ...s, thoughts: [], error: `${unmet} It’s open as a new version; your earlier one is kept.` })); switchPlan(slug, ev.slug); return; }
          const after = mid(ev.plan as TripPlan), d = after != null && before != null ? Math.round((after - before) / 10) * 10 : null;
          up((s) => ({ ...s, thoughts: [], result: `${(s.summary ?? "Your change is in").replace(/[.\s]+$/, "")}.${d == null ? "" : Math.abs(d) < 300 ? " The estimate is about the same." : ` The estimate goes ${d > 0 ? "up" : "down"} by ${inr(Math.abs(d))}, to ${inr(Math.round(after! / 10) * 10)}.`}` }));
          switchPlan(slug, ev.slug);
        } else if (ev.type === "error") { settled = true; up((s) => ({ ...s, error: ev.error, thoughts: [], tool: undefined })); }
      }, abort.current.signal);
      if (!settled && !abort.current.signal.aborted) up((s) => ({ ...s, error: "The answer was cut off. Try again." }));
    } catch (e) {
      up((s) => ({ ...s, error: (e as Error).message }));
    } finally {
      planning.current = false;
      setBusy(false);
    }
  }

  const working = busy && !say?.result && !say?.error;
  return (
    <div className="a-ai a-glass">
      {say && (
        <div className="a-say" ref={box} role="status" aria-live="polite">
          <button type="button" className="a-x" aria-label="Close answer" style={{ float: "right", justifySelf: "end" }} onClick={() => setSay(null)} disabled={busy}><Icon name="close" size={14} /></button>
          <p><b style={{ color: "var(--text)" }}>{say.question}</b></p>
          {say.result ? <p><b style={{ color: "var(--good)" }}>✓ New version ready.</b> {say.result} Your earlier version is kept.</p> : (
            <>
              {say.text && <p>{say.text.replace(/\*\*/g, "")}</p>}
              {say.thoughts.map((t, i) => <p key={i}><span className="a-who">{t.who}</span>{t.text}</p>)}
              {working && <p><span className="a-spin" />{say.tool ?? (say.summary ? "Planning the new version" : "Thinking")}…</p>}
              {say.error && <p className="a-err">{say.error}</p>}
            </>
          )}
        </div>
      )}
      <div className="a-chips">
        {suggestions(plan).map((s) => <button key={s} type="button" className="a-chip" disabled={busy} onClick={() => send(s)}>{s}</button>)}
        {plan.parent && <button type="button" className="a-chip" disabled={busy} onClick={() => { setSay(null); switchPlan(slug, plan.parent!); }}>Back to the previous version</button>}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void send(draft); }}>
        <Icon name="sparkle" />
        <input ref={input} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Ask or tweak this journey" placeholder="Ask or tweak this journey…" autoComplete="off" maxLength={2000} />
        <button className="a-send" aria-label="Send" disabled={busy || !draft.trim()}><Icon name="up" /></button>
      </form>
    </div>
  );
}
