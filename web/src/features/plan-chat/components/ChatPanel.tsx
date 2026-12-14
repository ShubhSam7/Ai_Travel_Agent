"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import type { ChatEntry, RefinePatch } from "@/shared/api/types";
import { applyPatch, getChat, sendChat, type ChatEvent } from "../api/chatApi";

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
  const logRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    getChat(slug).then(setEntries).catch(() => setEntries([]));
    return () => abortRef.current?.abort();
  }, [slug]);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [entries, streaming]);

  async function send(message: string) {
    const text = message.trim();
    if (!text || streaming) return;
    setDraft("");
    setError(null);
    setEntries((e) => [...e, { role: "user", content: text }]);
    setStreaming({ text: "" });
    const abort = new AbortController();
    abortRef.current = abort;
    let finished = false;
    try {
      await sendChat(slug, text, (ev: ChatEvent) => {
        if (ev.type === "token") setStreaming((s) => ({ ...s, text: (s?.text ?? "") + ev.text, tool: undefined }));
        else if (ev.type === "tool") setStreaming((s) => ({ text: s?.text ?? "", proposal: s?.proposal, tool: ev.label }));
        else if (ev.type === "proposal") setStreaming((s) => ({ text: s?.text ?? "", tool: s?.tool, proposal: ev.patch }));
        else if (ev.type === "done") {
          finished = true;
          setEntries((e) => [...e, { role: "assistant", content: ev.content, proposal: ev.proposal }]);
        } else if (ev.type === "error") {
          finished = true;
          setError(ev.error);
        }
      }, abort.signal);
      if (!finished && !abort.signal.aborted) setError("The answer was cut off. Try again.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setStreaming(null);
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
            {m.proposal && proposalCard(m.proposal)}
          </div>
        ))}
        {streaming && (
          <div className="bubble bubble--assistant">
            {streaming.tool && <p className="muted small">⏳ {streaming.tool}…</p>}
            {streaming.text ? <Rich text={streaming.text} /> : !streaming.tool && <p className="muted small">Thinking…</p>}
          </div>
        )}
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
        <button type="submit" className="btn btn--primary" disabled={!draft.trim() || !!streaming}>Send</button>
      </form>
    </aside>
  );
}
