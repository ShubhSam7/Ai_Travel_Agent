// Calendar dates as "YYYY-MM-DD" in the user's *local* timezone.
// (toISOString() is UTC: in India between 00:00 and 05:30 it returns yesterday.)

const pad = (n: number) => String(n).padStart(2, "0");

export function localISO(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function parseISO(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function addDaysISO(iso: string, days: number): string {
  const d = parseISO(iso);
  d.setDate(d.getDate() + days);
  return localISO(d);
}

/** Only call from effects/event handlers — never during render (server and browser clocks differ). */
export function todayISO(): string {
  return localISO(new Date());
}
