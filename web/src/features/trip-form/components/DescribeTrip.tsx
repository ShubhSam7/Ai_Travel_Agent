"use client";

import { useRef, useState } from "react";

import type { ChatMessage, IntakeResult, TripRequestDraft } from "@/shared/api/types";
import { useSessionState } from "@/shared/lib/useSessionState";
import { Chip } from "@/shared/ui/Chip";
import { Icon } from "@/shared/ui/Icon";
import { readTrip } from "../api/intakeApi";

const PLACEHOLDER = "e.g., 'Delhi se 4 log, 5 din, 40k mein Himachal: Jibhi, Shoja, Tirthan'";

/** One-tap starting points: they fill the box (not the form) so the user can tweak them before sending. */
const QUICK = [
  { label: "Beach trip from Pune", text: "Beach trip from Pune for 3 friends in December, 4 days, 30k budget, beaches and food" },
  { label: "10-day Northeast India", text: "10-day Northeast India trip from Delhi for 2 people in March, nature and culture" },
  { label: "Himachal valley loop", text: "Delhi se 2 log, 6 din, Himachal valley loop: Jibhi, Shoja, Tirthan Valley, April mein, nature aur trekking" },
];

/**
 * Describe the trip in your own words (English, Hindi or Hinglish). The AI fills in the form below and asks
 * short follow-up questions; answers can be typed or tapped. The form stays fully editable.
 */
export function DescribeTrip({ onDraft, onPlan, planning }: {
  onDraft: (draft: TripRequestDraft, description: string) => void;
  onPlan: () => void;
  planning: boolean;
}) {
  // The conversation is kept for the browser tab, like the form, so going back doesn't lose it.
  const [text, setText] = useSessionState("trip-describe-text", "");
  const [messages, setMessages] = useSessionState<ChatMessage[]>("trip-describe-messages", []);
  const [draft, setDraft] = useSessionState<TripRequestDraft | null>("trip-describe-draft", null);
  const [result, setResult] = useSessionState<IntakeResult | null>("trip-describe-result", null);
  const box = useRef<HTMLTextAreaElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [blank, setBlank] = useState(false);

  async function send(content: string) {
    const said = content.trim();
    if (busy) return;
    if (!said) { setBlank(true); return box.current?.focus(); }
    setBlank(false);
    const convo: ChatMessage[] = [...messages, { role: "user", content: said }];
    setBusy(true);
    setError(null);
    try {
      const res = await readTrip(convo, draft);
      setMessages([...convo, { role: "assistant", content: res.reply }]);
      setDraft(res.request);
      setResult(res);
      setText("");
      onDraft(res.request, convo.filter((m) => m.role === "user").map((m) => m.content).join(" · "));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const reset = () => {
    setText("");
    setMessages([]);
    setDraft(null);
    setResult(null);
    setError(null);
  };

  return (
    <section className="card describe" aria-labelledby="describe-title">
      <div className="card__head">
        <h2 id="describe-title">Describe your trip in your own words</h2>
        {messages.length > 0 && (
          <button type="button" className="btn btn--link small" onClick={reset}>Start over</button>
        )}
      </div>

      {messages.length > 0 && (
        <ol className="describe__log">
          {messages.map((m, i) => (
            <li key={i} className={`bubble bubble--${m.role}`}>{m.content}</li>
          ))}
        </ol>
      )}

      {result && result.questions.length > 0 && (
        <div className="describe__questions">
          {result.questions.map((q) => (
            <div key={q.field + q.text} className="describe__q">
              <strong>{q.text}</strong>
              {q.options.length > 0 && (
                <div className="chips">
                  {q.options.map((o) => (
                    <Chip key={o} selected={false} onClick={() => send(o)}>{o}</Chip>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      <form
        className="describe__form"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <textarea
          ref={box}
          className="describe__text"
          aria-describedby={blank ? "describe-hint" : undefined}
          value={text}
          rows={messages.length ? 2 : 3}
          onChange={(e) => { setBlank(false); setText(e.target.value); }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(text);
            }
          }}
          placeholder={messages.length ? "Answer the questions or add details…" : PLACEHOLDER}
          aria-label="Describe your trip"
          maxLength={2000}
        />
        <div className="describe__actions">
          <div className="chips">
            {!messages.length && QUICK.map((q) => (
              <button key={q.label} type="button" className="chip" onClick={() => { setBlank(false); setText(q.text); }}>{q.label}</button>
            ))}
          </div>
          <button type="submit" className="btn btn--primary" disabled={busy}>
            <Icon name="sparkle" size={16} /> {busy ? "Reading…" : messages.length ? "Send" : "Plan with AI"}
          </button>
        </div>
      </form>

      {blank && <p id="describe-hint" className="form__error" role="alert">{messages.length ? "Type an answer first." : "Type where you’d like to go, or tap an example above."}</p>}
      {error && <p className="form__error" role="alert">{error}</p>}
      {result?.ready && (
        <div className="describe__ready">
          <Icon name="check" size={16} />
          <span>Trip details are filled in below. Check them, or</span>
          <button type="button" className="btn btn--primary btn--small" onClick={onPlan} disabled={planning}>
            {planning ? "Starting…" : "Build it now →"}
          </button>
        </div>
      )}
    </section>
  );
}
