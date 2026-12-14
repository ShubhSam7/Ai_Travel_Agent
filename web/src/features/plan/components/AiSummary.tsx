import type { AiNotes } from "@/shared/api/types";

/** The Narrator's layer on top of the computed plan: overview, best tips (with sources), watch-outs, savings. */
export function AiSummary({ ai }: { ai: AiNotes | null | undefined }) {
  if (!ai) {
    return <p className="muted small ai-off">AI summary unavailable for this plan. Everything below is complete.</p>;
  }
  return (
    <section className="card ai-summary" aria-label="AI trip summary">
      <p className="ai-summary__overview">{ai.overview}</p>
      {ai.top_tips.length > 0 && (
        <>
          <h3>Best tips</h3>
          <ul>
            {ai.top_tips.map((t) => (
              <li key={t.text}>
                {t.text}
                {t.source_url && <> <a href={t.source_url} target="_blank" rel="noreferrer" className="small">source ↗</a></>}
              </li>
            ))}
          </ul>
        </>
      )}
      {ai.watch_outs.length > 0 && (
        <>
          <h3>Watch out</h3>
          <ul>{ai.watch_outs.map((w) => <li key={w}>{w}</li>)}</ul>
        </>
      )}
      {ai.savings.length > 0 && (
        <>
          <h3>Ways to save</h3>
          <ul>{ai.savings.map((s) => <li key={s}>{s}</li>)}</ul>
        </>
      )}
      <p className="muted small">✨ Written by AI from the data in this plan; prices and trains come from the sources below.</p>
    </section>
  );
}
