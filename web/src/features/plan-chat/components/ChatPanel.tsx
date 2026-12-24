"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import type { AgentName, ChatEntry, RefinePatch, TripPlan } from "@/shared/api/types";
import { switchPlan } from "@/shared/lib/activePlan";
import { replanVerdict } from "@/shared/budget/budget";
import { rememberHint } from "@/shared/lib/travelerDna";
import { applyPatch, getChat, sendChat, type ChatEvent } from "@/shared/api/chat";
import { getPlan } from "@/shared/api/usePlan";

interface Replan { summary: string; thoughts: { agent: AgentName; text: string }[] }
const AGENT: Record<AgentName, string> = { brain: "Brain", scout: "Scout", transit: "Transit", stays: "Stays", critic: "Critic" };

const STARTERS = ["Is any day too tiring?", "What should I pack?", "Make it cheaper", "Kya khana try karein?"];

/** Very small markdown: **bold**, line breaks and "- " bullets. Text is rendered as text, never as HTML. */
function Rich({ text }: { text: string }) {
  return (
    <>
      {text.split("\n").map((line, i) => {
        const bullet = /^\s*[-*•]\s+/.test(line);
        const parts = line.replace(/^\s*[-*•]\s+/, "").split(/(\*\*[^*]+\*\*)/g);
        const body = parts.map((p, j) => (p.startsWith("**") && p.endsWith("**") ? <strong key={j}>{p.slice(2, -2)}</strong> : p));
        return bullet ? <div key={i} className="chat__bullet">• {body}</div> : <p key={i}>{body}</p>;
      })}
    </>
  );
}

export default function ChatPanel({ slug, onClose }: { slug: string; onClose: () => void }) {
  const router = useRouter();
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState<{ text: string; tool?: string; proposal?: RefinePatch } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [replan, setReplan] = useState<Replan | null>(null); // a change being planned as a new version
  const [notice, setNotice] = useState<string | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // The history follows the active version: after an edit the server copied this conversation to the new slug.
  useEffect(() => {
    let off = false;
    getChat(slug).then((h) => !off && setEntries(h)).catch(() => !off && setEntries([]));
    return () => {
      off = true;
    };
  }, [slug]);
  const replanning = useRef(false);
  // Closing the drawer stops an answer, but not an update in progress: the page still switches when it's ready.
  useEffect(() => () => {
    if (!replanning.current) abortRef.current?.abort();
  }, []);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [entries, streaming, replan]);

  async function send(message: string) {
    const text = message.trim();
    if (!text || streaming || replan) return;
    setDraft("");
    setError(null);
    setNotice(null);
    setEntries((e) => [...e, { role: "user", content: text }]);
    setStreaming({ text: "" });
    const abort = new AbortController();
    abortRef.current = abort;
    let finished = false;
    const before = await getPlan(slug).then((r) => r.plan).catch(() => null);
    try {
      await sendChat(slug, text, (ev: ChatEvent) => {
        if (ev.type === "token") setStreaming((s) => ({ ...s, text: (s?.text ?? "") + ev.text, tool: undefined }));
        else if (ev.type === "tool") setStreaming((s) => ({ text: s?.text ?? "", proposal: s?.proposal, tool: ev.label }));
        else if (ev.type === "proposal") setStreaming((s) => ({ text: s?.text ?? "", tool: s?.tool, proposal: ev.patch }));
        else if (ev.type === "dna_hint") {
          rememberHint(ev);
          setNotice(`Saved to your preferences: ${ev.value}`);
        } else if (ev.type === "done") {
          finished = true;
          setStreaming(null);
          setEntries((e) => [...e, { role: "assistant", content: ev.content }]);
        } else if (ev.type === "replanning") {
          replanning.current = true;
          setReplan({ summary: ev.summary, thoughts: [] });
        } else if (ev.type === "agent_thought" || ev.type === "critic_check") {
          setReplan((r) => r && { ...r, thoughts: [...r.thoughts, { agent: ev.agent, text: ev.message }].slice(-4) });
        } else if (ev.type === "plan_updated") {
          setReplan(null);
          const v = before ? replanVerdict(before, ev.plan as TripPlan, text) : null;
          setNotice(`${v && !v.met ? `Not there yet. ${v.text}` : "Your plan is updated."} The previous version keeps its own link.`);
          switchPlan(slug, ev.slug); // page, URL and this drawer move to the new version
        } else if (ev.type === "error") {
          finished = true;
          setReplan(null);
          setError(ev.error);
        }
      }, abort.signal);
      if (!finished && !abort.signal.aborted) setError("The answer was cut off. Try again.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      replanning.current = false;
      setStreaming(null);
      setReplan(null);
    }
  }

  async function apply(patch: RefinePatch) {
    setApplying(true);
    setError(null);
    try {
      const { slug: next } = await applyPatch(slug, patch);
      router.push(`/p/${next}`);
    } catch (e) {
      setError((e as Error).message);
      setApplying(false);
    }
  }

  const proposalCard = (p: RefinePatch) => (
    <div className="chat__proposal">
      <strong>Proposed change</strong>
      <p>{p.summary}</p>
      <button type="button" className="btn btn--primary btn--small" disabled={applying} onClick={() => apply(p)}>
        {applying ? "Re-planning…" : "Apply → new version"}
      </button>
      <p className="muted small">Your current plan and its link stay as they are.</p>
    </div>
  );

  return (
    <aside className="chat no-print" aria-label="Trip assistant">
      <header className="chat__head">
        <strong>✨ Trip assistant</strong>
        <button type="button" className="btn btn--ghost btn--small" onClick={onClose} aria-label="Close chat">✕</button>
      </header>

      <div className="chat__log" ref={logRef} aria-live="polite">
        {entries.length === 0 && !streaming && (
          <div className="chat__empty">
            <p className="muted">Ask anything about this plan, or ask for a change. English, Hindi or Hinglish.</p>
            <div className="chips">
              {STARTERS.map((s) => <button key={s} type="button" className="chip" onClick={() => send(s)}>{s}</button>)}
            </div>
          </div>
        )}
        {entries.map((m, i) => (
          <div key={i} className={`bubble bubble--${m.role}`}>
            {m.role === "assistant" ? <Rich text={m.content} /> : m.content}
            {m.applied && <p className="chat__applied small">Applied as a new version: {m.applied.summary}</p>}
            {m.proposal && proposalCard(m.proposal)}
          </div>
        ))}
        {streaming && (
          <div className="bubble bubble--assistant">
            {streaming.tool && <p className="muted small">⏳ {streaming.tool}…</p>}
            {streaming.text ? <Rich text={streaming.text} /> : !streaming.tool && <p className="muted small">Thinking…</p>}
          </div>
        )}
        {replan && (
          <div className="chat__replan" role="status">
            <p><span className="spinner" aria-hidden /> <strong>Updating your plan</strong> · {replan.summary}</p>
            {replan.thoughts.map((th, i) => (
              <p key={i} className="small"><span className={`agent agent--${th.agent}`}>{AGENT[th.agent]}</span> {th.text}</p>
            ))}
          </div>
        )}
        {notice && !replan && <p className="chat__notice small" role="status">{notice}</p>}
        {error && <p className="form__error" role="alert">{error}</p>}
      </div>

      <form
        className="chat__input"
        onSubmit={(e) => {
          e.preventDefault();
          send(draft);
        }}
      >
        <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Ask or request a change…" maxLength={2000}
          aria-label="Message" />
        <button type="submit" className="btn btn--primary" disabled={!draft.trim() || !!streaming || !!replan}>Send</button>
      </form>
    </aside>
  );
}
