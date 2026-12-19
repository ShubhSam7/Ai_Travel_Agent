/** Brand mark: a mountain ridge. Same art as app/icon.svg (favicon). */
export function Logo({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M3 19l6.5-12 4 7 2-3L21 19z" />
    </svg>
  );
}
