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
      <defs>
        <linearGradient id="logo-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ff9a4d" />
          <stop offset="1" stopColor="#d9480f" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="15" fill="url(#logo-g)" />
      <path d="M15 49 Q20 36 28 40 T40 44" fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeDasharray="0.1 5.6" opacity="0.95" />
      <circle cx="15" cy="49" r="4" fill="#fff" />
      <circle cx="28" cy="40" r="2.6" fill="#fff" />
      <path d="M41 11.5c6.4 0 11.5 5 11.5 11.3 0 8.4-11.5 20.7-11.5 20.7S29.5 31.2 29.5 22.8c0-6.3 5.1-11.3 11.5-11.3z" fill="#fff" />
      <circle cx="41" cy="22.8" r="4.4" fill="#e8590c" />
    </svg>
  );
}
