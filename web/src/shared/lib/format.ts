const inrFmt = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export const inr = (n: number) => `₹${inrFmt.format(Math.round(n))}`;

export function inrRange(lo: number, hi: number): string {
  if (Math.abs(hi - lo) < 50) return inr(lo);
  return `${inr(lo)}–${inrFmt.format(Math.round(hi))}`;
}

export function duration(min?: number | null): string {
  if (!min) return "";
  const h = Math.floor(min / 60);
  const m = min % 60;
  return h ? `${h}h${m ? ` ${m}m` : ""}` : `${m}m`;
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

type DateParts = { weekday?: "short"; day?: "numeric"; month?: "short"; year?: "numeric" };

/** "Fri, 8 Jan". Built by hand (not toLocaleDateString) so server and browser render identical text. */
export function niceDate(iso?: string | null, opts: DateParts = { weekday: "short", day: "numeric", month: "short" }) {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return "";
  const wd = WEEKDAYS[new Date(y, m - 1, d).getDay()];
  const parts = [opts.day ? String(d) : "", opts.month ? MONTHS[m - 1] : "", opts.year ? String(y) : ""].filter(Boolean).join(" ");
  return opts.weekday ? `${wd}, ${parts}` : parts;
}

export const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The one typical total for a cost range, to the nearest ₹10 (same rounding as the server). */
export const typical = (c: { low_inr: number; high_inr: number }) => Math.round((c.low_inr + c.high_inr) / 20) * 10;
