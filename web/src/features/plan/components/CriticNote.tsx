import type { PlanReview } from "@/shared/api/types";

const KIND: Record<string, string> = { dates: "Dates", budget: "Budget", fatigue: "Pace", season: "Season", geo: "Route", stay: "Stay", closed: "Closed", time: "Timing" };

/** What the Reality Critic checked, and what its one revision fixed. Older plans have no review. */
export function CriticNote({ review }: { review?: PlanReview | null }) {
  if (!review) return null;
  return (
    <details className="critic" open={review.issues.some((i) => !i.fixed && i.severity === "critical")}>
      <summary>
        <span className="agent agent--critic">Critic</span>
        <span>
          <strong>Checked by the Reality Critic</strong>
          <span className="muted"> · {review.summary}</span>
        </span>
      </summary>
      {review.issues.length > 0 && (
        <ul>
          {review.issues.map((i) => (
            <li key={i.kind + i.message} className={i.fixed ? "critic__fixed" : ""}>
              <span className="critic__kind">{KIND[i.kind] ?? i.kind}</span>
              {i.message}
              {i.fixed && <span className="critic__tag"> · fixed</span>}
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}
