"""Narrator: the LLM writes an overview, a note per day, the best tips and watch-outs on top of the computed plan.
When the trip is over budget it also asks for concrete savings. It reads only the plan digest, and tips are kept
only when their source link really is in the plan."""

from __future__ import annotations

import asyncio

from pydantic import BaseModel, Field

from backend.app import llm, prompts
from backend.app.digest import plan_digest
from backend.app.models import AiNotes, TripPlan


class _Savings(BaseModel):
    savings: list[str] = Field(default_factory=list)


def over_budget(plan: TripPlan) -> bool:
    b = plan.request.budget_inr
    return bool(b and plan.total_cost and plan.total_cost.mid > b)


async def narrate(plan: TripPlan) -> AiNotes:
    digest = plan_digest(plan)
    rule = prompts.language_rule(plan.request.description)
    notes_job = llm.complete_json("reasoner", [
        {"role": "system", "content": prompts.NARRATOR.format(language_rule=rule)},
        {"role": "user", "content": digest},
    ], AiNotes, temperature=0.4, max_tokens=2000)
    jobs = [notes_job]
    if over_budget(plan):
        jobs.append(llm.complete_json("reasoner", [
            {"role": "system", "content": prompts.SAVINGS.format(language_rule=rule)},
            {"role": "user", "content": digest},
        ], _Savings, temperature=0.3, max_tokens=600))
    res = await asyncio.gather(*jobs, return_exceptions=True)
    if isinstance(res[0], BaseException):
        raise res[0]
    notes: AiNotes = res[0]
    if len(res) > 1 and not isinstance(res[1], BaseException):
        notes.savings = res[1].savings[:3]
    return ground(notes, plan)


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
