"""Intake agent: the user's own words (English / Hindi / Hinglish) → a trip request draft + follow-up questions.

The LLM does the understanding; the server then checks what it can check for certain: required fields,
dates in the past, and place names that exist in more than one state.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json

from backend.app import llm, prompts
from backend.app.models import ChatMessage, IntakeQuestion, IntakeResult, TripRequestDraft
from mcp_servers.common.geocode import candidate_states

INTERESTS = {"trekking", "water", "beach", "nature", "sightseeing", "culture", "adventure", "food"}


async def intake(messages: list[ChatMessage], draft: TripRequestDraft | None = None,
                 today: dt.date | None = None) -> IntakeResult:
    today = today or dt.date.today()
    draft = draft or TripRequestDraft()
    said = [m.content for m in reversed(messages) if m.role == "user"]
    system = prompts.INTAKE.format(today=f"{today.isoformat()} ({today:%A})", language_rule=prompts.reply_language(*said)) + \
        "\n\nCurrent draft: " + json.dumps(draft.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
    msgs = [{"role": "system", "content": system}] + [m.model_dump() for m in messages[-12:]]
    res = await llm.complete_json("reasoner", msgs, IntakeResult, temperature=0.2, max_tokens=1000)

    # Keep what earlier turns already established; the model only has to send what it learned or changed.
    res.request = TripRequestDraft.model_validate(res.request.merged_into(draft.model_dump(mode="json", exclude_none=True)))
    res.request.interests = [i for i in dict.fromkeys(x.strip().lower() for x in res.request.interests) if i in INTERESTS]
    await check(res, today)
    return res


async def check(res: IntakeResult, today: dt.date) -> None:
    """Add the questions the server can be sure about, then decide if the draft is ready to plan."""
    r, asked = res.request, {q.field for q in res.questions}

    def ask(field: str, text: str, options: list[str] | None = None) -> None:
        if field not in asked:
            res.questions.append(IntakeQuestion(field=field, text=text, options=options or []))
            asked.add(field)

    if r.start_date and r.start_date < today:
        r.start_date = None
        ask("start_date", "That date has already passed. When do you want to go?")
    if r.start_date and r.return_date and not r.days:
        r.days = max((r.return_date - r.start_date).days + 1, 1)

    names = ([r.origin] if r.origin else []) + [s.place for s in r.stops]
    found = await asyncio.gather(*(candidate_states(n) for n in names), return_exceptions=True)
    for name, states in zip(names, found):
        if isinstance(states, list) and states:
            ask("place", f"Which {name}?", [f"{name}, {s}" for s in states])

    if not r.origin:
        ask("origin", "Where will you start from?")
    if not r.stops and not r.interests:
        ask("stops", "Where do you want to go? Or tell me what you like (hills, beaches, food…) and I'll suggest.")
    if not r.start_date:
        ask("start_date", "When do you want to start?")
    if not r.days and not r.return_date:
        ask("days", "For how many days?", ["3", "5", "7"])

    required_missing = not r.origin or (not r.stops and not r.interests) or not r.start_date or not (r.days or r.return_date)
    blocking = {"origin", "start_date", "days", "place"} | (set() if r.interests else {"stops"})  # interests → we can suggest
    res.ready = not required_missing and not any(q.field in blocking for q in res.questions)
    res.questions = res.questions[:3]
