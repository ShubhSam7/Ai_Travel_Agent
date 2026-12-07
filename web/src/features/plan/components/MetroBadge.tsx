import type { MetroInfo } from "@/shared/api/types";

export function MetroBadge({ metro }: { metro?: MetroInfo | null }) {
  if (!metro) return null;
  const title = [metro.systems.join(", "), metro.lines.length ? `Lines: ${metro.lines.join(", ")}` : "", metro.note ?? ""]
    .filter(Boolean)
    .join(" · ");
  return (
    <span className={`metro ${metro.has_metro ? "metro--yes" : "metro--no"}`} title={title}>
      <span aria-hidden>Ⓜ</span> {metro.has_metro ? metro.systems[0] ?? "Metro" : "No metro"}
      {metro.has_metro && metro.lines.length > 0 && <span className="muted"> · {metro.lines.length} lines</span>}
    </span>
  );
}

export function MetroDetail({ metro }: { metro?: MetroInfo | null }) {
  if (!metro) return null;
  return (
    <div className="metro-detail small">
      <MetroBadge metro={metro} />
      {metro.lines.length > 0 && <span className="muted"> {metro.lines.slice(0, 6).join(" · ")}</span>}
      {metro.note && <p className="muted">{metro.note}</p>}
    </div>
  );
}
