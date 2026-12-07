import type { CostBand } from "@/shared/api/types";
import { inr, inrRange } from "@/shared/lib/format";

export function CostBreakdown({ parts, total, budget }: { parts: Record<string, CostBand>; total: CostBand; budget?: number | null }) {
  const mid = (c: CostBand) => (c.low_inr + c.high_inr) / 2;
  const scale = Math.max(mid(total), budget ?? 0) || 1;
  return (
    <div className="costs">
      {Object.entries(parts).map(([k, c]) => (
        <div key={k} className="costs__row">
          <span>{k}</span>
          <div className="costs__bar"><div style={{ width: `${(mid(c) / scale) * 100}%` }} /></div>
          <span className="costs__val">{inrRange(c.low_inr, c.high_inr)}</span>
        </div>
      ))}
      <div className="costs__row costs__total">
        <span>Total</span>
        <div className="costs__bar">
          <div style={{ width: `${(mid(total) / scale) * 100}%` }} />
          {budget ? <i className="costs__budget" style={{ left: `${(budget / scale) * 100}%` }} title={`Budget ${inr(budget)}`} /> : null}
        </div>
        <span className="costs__val">{inrRange(total.low_inr, total.high_inr)}</span>
      </div>
      {budget ? <p className="muted small">The marker shows your budget of {inr(budget)}.</p> : null}
    </div>
  );
}
