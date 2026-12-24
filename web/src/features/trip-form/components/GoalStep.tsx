"use client";

import { Icon } from "@/shared/ui/Icon";
import type { FormState } from "../model/form";
import { GOALS, hasGoal, toggleGoal } from "../model/goals";

/**
 * The first screen: what the trip is for. The answer pre-fills interests and pace in the planner that follows.
 * Each card shows public/goals/<photo>.jpg (portrait 3:4); until that file exists its colour shows instead.
 */
export function GoalStep({ form, onChange, onContinue, onDescribe }: {
  form: FormState;
  onChange: (update: (f: FormState) => FormState) => void;
  onContinue: () => void;
  onDescribe: () => void;
}) {
  const any = GOALS.some((g) => hasGoal(form, g));
  return (
    <form className="goals" onSubmit={(e) => { e.preventDefault(); onContinue(); }}>
      <header className="goals__intro">
        <h1 id="goals-title">What do you <em>want</em> from this trip?</h1>
        <p id="goals-hint">Choose as many as you like. We&apos;ll plan your days around them.</p>
      </header>

      <div className="goals__grid" role="group" aria-labelledby="goals-title" aria-describedby="goals-hint">
        {GOALS.map((g) => (
          <label key={g.key} className={`goal goal--${g.photo}`} style={{ ["--photo" as string]: `url("/goals/${g.photo}.jpg")` }}>
            <input type="checkbox" checked={hasGoal(form, g)} onChange={() => onChange((f) => toggleGoal(f, g))} />
            <span className="goal__emoji" aria-hidden>{g.emoji}</span>
            <span className="goal__text">
              <span className="goal__label">{g.label}</span>
              <span className="goal__hint">{g.hint}</span>
            </span>
            <span className="goal__check" aria-hidden><Icon name="check" size={14} /></span>
          </label>
        ))}
      </div>

      <button type="button" className="goals__own" onClick={onDescribe}>
        <Icon name="sparkle" size={16} /> Describe it in your own words instead
      </button>

      <div className="goals__foot">
        <button type="submit" className="btn btn--primary btn--cta">
          {any ? "Continue" : "Skip for now"} <Icon name="arrow" size={16} />
        </button>
      </div>
    </form>
  );
}
