"use client";

import { useEffect, useRef, useState } from "react";

import { sendChat, type ChatEvent } from "@/shared/api/chat";
import type { TripPlan } from "@/shared/api/types";
import { switchPlan } from "@/shared/lib/activePlan";
import { replanVerdict } from "@/shared/budget/budget";
import { AGENT_LABEL } from "@/shared/lib/steps";
import { rememberHint } from "@/shared/lib/travelerDna";
import { Icon } from "@/shared/ui/Icon";
import { suggestions } from "../model/nodes";

interface Say { question: string; text: string; tool?: string; summary?: string; thoughts: { who: string; text: string }[]; result?: { met: boolean; text: string }; error?: string }

/** Ask about the trip or change it. Changes are planned for real, as a new version; the map follows. */
export function Dock({ slug, plan, touring }: { slug: string; plan: TripPlan; touring?: boolean }) {
  const [draft, setDraft] = useState(""), [busy, setBusy] = useState(false), [say, setSay] = useState<Say | null>(null), [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null), input = useRef<HTMLInputElement>(null), abort = useRef<AbortController | null>(null), planning = useRef(false);
  useEffect(() => { box.current?.scrollTo(0, 1e5); }, [say]);
  // Leaving the page stops an answer, but a change being planned still finishes as its own version.
  useEffect(() => () => { if (!planning.current) abort.current?.abort(); }, []);
  useEffect(() => { if (window.location.hash === "#ask") input.current?.focus(); }, []);

  async function send(message: string) {
    const q = message.trim();
    if (!q || busy) return;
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
          const v = replanVerdict(plan, ev.plan as TripPlan, q);
          settled = true;
          up((s) => ({ ...s, thoughts: [], result: { met: v.met, text: v.met ? `${(s.summary ?? "Your change is in").replace(/[.\s]+$/, "")}. ${v.text}` : v.text } }));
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
    <div className="a-ai a-glass" onFocus={() => setOpen(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
      {say && (
        <div className="a-say" ref={box} role="status" aria-live="polite">
          <button type="button" className="a-x" aria-label="Close answer" style={{ float: "right", justifySelf: "end" }} onClick={() => setSay(null)} disabled={busy}><Icon name="close" size={14} /></button>
          <p><b style={{ color: "var(--text)" }}>{say.question}</b></p>
          {say.result ? (
            <p>{say.result.met ? <b style={{ color: "var(--good)" }}>✓ New version ready.</b> : <b className="a-err">Not there yet.</b>} {say.result.text} Your earlier version is kept.</p>
          ) : (
            <>
              {say.text && <p>{say.text.replace(/\*\*/g, "")}</p>}
              {say.thoughts.map((t, i) => <p key={i}><span className="a-who">{t.who}</span>{t.text}</p>)}
              {working && <p><span className="a-spin" />{say.tool ?? (say.summary ? "Planning the new version" : "Thinking")}…</p>}
              {say.error && <p className="a-err">{say.error}</p>}
            </>
          )}
        </div>
      )}
      {open && !busy && !touring && <div className="a-chips" onMouseDown={(e) => e.preventDefault()}>{/* only while asking, so the map stays in view; a tap keeps the focus here */}
        {suggestions(plan).map((s) => <button key={s} type="button" className="a-chip" onClick={() => send(s)}>{s}</button>)}
        {plan.parent && <button type="button" className="a-chip" onClick={() => { setSay(null); switchPlan(slug, plan.parent!); }}>Back to the previous version</button>}
      </div>}
      <form onSubmit={(e) => { e.preventDefault(); void send(draft); }}>
        <Icon name="sparkle" />
        <input id="ask" ref={input} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Ask or tweak this journey" placeholder="Ask or tweak this journey…" autoComplete="off" maxLength={2000} />
        <button className="a-send" aria-label="Send" disabled={busy || !draft.trim()}><Icon name="up" /></button>
      </form>
    </div>
  );
}
