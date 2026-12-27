import type { TripIdea } from "@/shared/api/types";

/** Ways to make a trip fit its budget or dates, worked out by the backend (ideas.py). */
export function Ideas({ ideas, title }: { ideas?: TripIdea[]; title: string }) {
  if (!ideas?.length) return null;
  return (
    <div style={{ marginTop: 12 }}>
      <b>{title}</b>
      <ul className="a-list">{ideas.map((i) => <li key={i.text}>{i.text}</li>)}</ul>
    </div>
  );
}
