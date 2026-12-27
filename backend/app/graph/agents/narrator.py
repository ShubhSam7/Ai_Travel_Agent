"""Narrator: the LLM writes an overview, a note per day, the best tips and watch-outs on top of the computed plan.
Ways to save are worked out in code (ideas.py), not here. It reads only the plan digest, and tips are kept
only when their source link really is in the plan."""

from __future__ import annotations

from backend.app import llm, money, prompts
from backend.app.digest import plan_digest
from backend.app.models import AiNotes, TripPlan


def state_budget(notes: AiNotes, plan: TripPlan) -> AiNotes:
    """Swap whatever the model said about the budget for the computed verdict."""
    line = money.budget_line(plan)
    if not line:
        return notes
    budget = plan.request.budget_inr
    notes.overview = money.with_verdict(notes.overview, line, budget)
    notes.watch_outs = [w for w in notes.watch_outs if not money.mentions_budget(w, budget)]
    for n in notes.day_notes:
        n.note = money.without_claims(n.note, budget)
    notes.day_notes = [n for n in notes.day_notes if n.note]
    return notes


async def narrate(plan: TripPlan) -> AiNotes:
    digest = plan_digest(plan)
    rule = prompts.language_rule(plan.request.description)
    notes = await llm.complete_json("reasoner", [
        {"role": "system", "content": prompts.NARRATOR.format(language_rule=rule)},
        {"role": "user", "content": digest},
    ], AiNotes, temperature=0.4, max_tokens=2000)
    notes.savings = []
    return state_budget(tell_gateway(ground(notes, plan), plan), plan)


def tell_gateway(notes: AiNotes, plan: TripPlan) -> AiNotes:
    """The way out of a small town is the advice people need most: if the summary left it out, add the planner's
    own sentence. English only: a summary in another language keeps its own voice, and the route card has the note."""
    for leg in plan.legs:
        for o in leg.options:
            if not (o.via and o.note) or (o is not leg.pick and leg.pick and o.duration_min >= leg.pick.duration_min):
                continue  # no advice to change to a route that is no faster
            if o.via not in notes.overview and prompts.detect_language(notes.overview) == "english":
                notes.overview = f"{notes.overview.rstrip()} {'' if o is leg.pick else 'If the budget allows, there is a faster way: '}{o.note}"
            return notes
    return notes


def ground(notes: AiNotes, plan: TripPlan) -> AiNotes:
    """Drop what the model could not have got from the plan: unknown days and links that aren't in the data."""
    days = {d.day for d in plan.days}
    notes.day_notes = [n for n in notes.day_notes if n.day in days]
    urls = {i.source_url for i in plan.insights if i.source_url} | {i.source_url for s in plan.stops for i in s.insights if i.source_url}
    for t in notes.top_tips:
        if t.source_url and t.source_url not in urls:
            t.source_url = None
    notes.top_tips = notes.top_tips[:5]
    notes.watch_outs = notes.watch_outs[:4]
    return notes
