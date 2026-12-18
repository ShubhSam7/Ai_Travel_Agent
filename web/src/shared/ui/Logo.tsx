/** Brand mark: a dotted route from home, via a stop, to a destination pin. Same art as app/icon.svg (favicon). */
export function Logo({ size = 28, title = "Trip Planner" }: { size?: number; title?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      className="logo"
      {...(title ? { role: "img", "aria-label": title } : { "aria-hidden": true })}
    >
      <rect width="64" height="64" rx="15" fill="#C85A32" />
      <path d="M15 49 Q20 36 28 40 T40 44" fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeDasharray="0.1 5.6" opacity="0.95" />
      <circle cx="15" cy="49" r="4" fill="#fff" />
      <circle cx="28" cy="40" r="2.6" fill="#fff" />
      <path d="M41 11.5c6.4 0 11.5 5 11.5 11.3 0 8.4-11.5 20.7-11.5 20.7S29.5 31.2 29.5 22.8c0-6.3 5.1-11.3 11.5-11.3z" fill="#fff" />
      <circle cx="41" cy="22.8" r="4.4" fill="#C85A32" />
    </svg>
  );
}
