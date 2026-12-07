import type { ReactNode } from "react";

export function Section({ id, title, aside, children }: { id?: string; title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="section">
      <header className="section__head">
        <h2>{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  );
}
