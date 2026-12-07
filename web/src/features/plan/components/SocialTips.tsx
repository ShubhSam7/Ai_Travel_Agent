import type { Insight } from "@/shared/api/types";
import { niceDate } from "@/shared/lib/format";

const SOURCE = {
  reddit: { icon: "👽", label: "Reddit", unit: "upvotes" },
  instagram: { icon: "📷", label: "Instagram", unit: "likes" },
  x: { icon: "𝕏", label: "X", unit: "likes" },
  wikivoyage: { icon: "📘", label: "Wikivoyage", unit: "" },
  web: { icon: "🌐", label: "Web", unit: "" },
} as const;

const TYPE = { warning: "⚠️ Heads-up", scam: "🚩 Scam alert", hidden_gem: "💎 Hidden gem", food: "🍛 Food", budget: "💰 Budget", tip: "💡 Tip" } as const;

const compact = new Intl.NumberFormat("en-IN", { notation: "compact" });

export function SocialTips({ insights }: { insights: Insight[] }) {
  if (!insights.length) return <p className="empty">No traveller tips found for this place yet.</p>;
  const order = ["reddit", "instagram", "x", "wikivoyage", "web"];
  const sorted = [...insights].sort((a, b) => order.indexOf(a.source ?? "web") - order.indexOf(b.source ?? "web"));
  return (
    <ul className="social">
      {sorted.map((t, i) => {
        const src = SOURCE[(t.source ?? "web") as keyof typeof SOURCE] ?? SOURCE.web;
        return (
          <li key={i} className={`social__item social__item--${t.type}`}>
            <div className="social__meta small">
              <span className="social__src">{src.icon} {src.label}</span>
              <span>{TYPE[t.type]}</span>
              {t.author && <span className="muted">@{t.author}</span>}
              {t.engagement != null && src.unit && <span className="muted">{compact.format(t.engagement)} {src.unit}</span>}
              {t.posted && <span className="muted">{niceDate(t.posted, { month: "short", year: "numeric" })}</span>}
            </div>
            <p>{t.text}</p>
            {t.source_url && (
              <a className="small" href={t.source_url} target="_blank" rel="noopener noreferrer">
                Open on {src.label} ↗
              </a>
            )}
          </li>
        );
      })}
    </ul>
  );
}
