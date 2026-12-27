"""Intake agent: the user's own words (English / Hindi / Hinglish) → a trip request draft + follow-up questions.

The LLM does the understanding; the server then checks what it can check for certain: required fields,
dates in the past, and place names that exist in more than one state.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re

from backend.app import llm, prompts
from backend.app.models import ChatMessage, IntakeQuestion, IntakeResult, TripBrief, TripRequestDraft
from backend.app.regions import in_words, settle
from mcp_servers.common.geocode import candidate_states, norm

# "in January", "jan mein". Only the clear short forms; "may" and "mar" are also ordinary words (English, Hindi).
_MONTHS = r"jan(?:uary)?|feb(?:ruary)?|march|apr(?:il)?|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
MONTH = re.compile(rf"\b({_MONTHS})\b|\b(?:in|of|this|next|early|mid|late|during)\s+(may|mar)\b|\b(may|mar)\s+(?:mein|me|month|end)\b", re.I)
# A wish that is really something to leave out: "no long drives", "nothing tiring", "without crowds".
NOT_THIS = re.compile(r"^(?:please\s+)?(?:no|not|nothing|never|without|avoid(?:ing)?|hates?|don['’]?t want)\s+(?!to\s+(?:be\s+)?miss)(?:to\s+)?(?:too\s+|any\s+)?(\S.*)$", re.I)
TWO = re.compile(r"\bhoneymoon|\bcouple\b(?! of)|\b(?:me and|with) my (?:wife|husband|girlfriend|boyfriend|partner|fianc[eé]e?)\b", re.I)
ONE = re.compile(r"(?<!not )(?<!n't )\b(?:solo|alone|by myself|just me|akel[aei])\b", re.I)
OTHERS = re.compile(r"\b(?:kids?|child\w*|son|sons|daughters?|bab(?:y|ies)|toddler|year[- ]old|parents?|mother|father|mom|dad|famil\w+|friends?|couples|dost\w*|bacch\w*|cousins?|group)\b", re.I)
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
    finish_brief(res, " ".join(reversed(said)))
    await check(res, today)
    res.brief.month = month_only(" ".join(reversed(said)), res.request.start_date)
    return res


def month_only(words: str, start: dt.date | None) -> int | None:
    """The month, when that is all they said about when. The model turns "in January" into 1 January, a day nobody named."""
    month = month_in(words)
    guessed = start and start.day == 1 and start.month == month and not re.search(r"\b(0?1|1st|first|new year)\b", words, re.I)
    return month if not start or guessed else None


def month_in(words: str) -> int | None:
    """The month they named; the last one when they changed their mind."""
    if not (found := MONTH.findall(words)):
        return None
    name = next(x for x in found[-1] if x)[:3].lower()
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(name) + 1


def _grounded(quote: str, words: str) -> bool:
    """Was this really said? Most of the quote's words are in what the traveller typed."""
    q = quote.lower().split()
    have = words.lower()
    return bool(q) and sum(w.strip(".,!?\"'") in have for w in q) >= 0.6 * len(q)


def party(words: str) -> int | None:
    """How many people, when the words settle it without a number: a honeymoon is two. None when others may come along."""
    if OTHERS.search(words):
        return None
    return 2 if TWO.search(words) else 1 if ONE.search(words) else None


def sort_limits(b: TripBrief) -> None:
    """"No long drives" is something to avoid, also when the model lists it with the things to include."""
    leave = [m[1] for x in b.must_haves if (m := NOT_THIS.match(x.strip()))]
    if leave:
        b.must_haves = [x for x in b.must_haves if not NOT_THIS.match(x.strip())]
        if quote := b.said.get("must_haves"):
            b.said.setdefault("avoid", quote)
        if not b.must_haves:
            b.said.pop("must_haves", None)
    b.avoid = list(dict.fromkeys([*(m[1] if (m := NOT_THIS.match(x.strip())) else x for x in b.avoid), *leave]))[:8]


def finish_brief(res: IntakeResult, words: str) -> None:
    """Make the brief trustworthy: a limit backed by a quote the traveller never typed is dropped, the region is held to
    real states, and everything the draft already knows comes from the draft."""
    b, r = res.brief, res.request
    for k, v in list(b.said.items()):
        if not _grounded(v, words):
            del b.said[k]
            if k == "avoid":
                b.avoid = []
            elif k == "must_haves":
                b.must_haves = []
    sort_limits(b)
    b.region = settle(b.region, words)
    if b.region and "region" not in b.said and not in_words(words) and r.stops:
        b.region = None  # worked out from the towns ("Jibhi" → Himachal), not asked for
    # "North East" sent back as a stop is the region again, not a town.
    r.stops = [s for s in r.stops if not in_words(s.place) and not (b.region and norm(s.place) == norm(b.region.name))]
    b.named_places, b.open = [s.place for s in r.stops], not r.stops
    r.travelers = r.travelers or party(words)
    b.people = r.travelers
    b.days_max = b.days_max or r.days
    b.days_min = b.days_min or b.days_max
    r.days = r.days or b.days_max


async def check(res: IntakeResult, today: dt.date) -> None:
    """Add the questions the server can be sure about, then decide if the draft is ready to plan."""
    r = res.request
    past = r.start_date is not None and r.start_date < today
    if past:
        r.start_date = None
    if r.start_date and r.return_date and not r.days:
        r.days = max((r.return_date - r.start_date).days + 1, 1)
    # Nobody is asked what they already said, not even because it sounds too short: that would hold up the trip on the
    # AI's guess, when the plan itself works out whether it fits and what would.
    known = {"origin": r.origin, "start_date": r.start_date, "days": r.days, "travelers": r.travelers}
    res.questions = [q for q in res.questions if not known.get(q.field)]
    asked = {q.field for q in res.questions}

    def ask(field: str, text: str, options: list[str] | None = None) -> None:
        if field not in asked:
            res.questions.append(IntakeQuestion(field=field, text=text, options=options or []))
            asked.add(field)

    if past:
        ask("start_date", "That date has already passed. When do you want to go?")

    names = ([r.origin] if r.origin else []) + [s.place for s in r.stops]
    found = await asyncio.gather(*(candidate_states(n) for n in names), return_exceptions=True)
    for name, states in zip(names, found):
        if isinstance(states, list) and states:
            ask("place", f"Which {name}?", [f"{name}, {s}" for s in states])

    if not r.origin:
        ask("origin", "Where will you start from?")
    if not r.stops and not r.interests and not res.brief.region:
        ask("stops", "Where do you want to go? Or tell me what you like (hills, beaches, food…) and I'll suggest.")
    if not r.start_date:
        ask("start_date", "When do you want to start?")
    if not r.days and not r.return_date:
        ask("days", "For how many days?", ["3", "5", "7"])

    required_missing = not r.origin or (not r.stops and not r.interests and not res.brief.region) or not r.start_date or not (r.days or r.return_date)
    blocking = {"origin", "start_date", "days", "place"} | (set() if r.interests or res.brief.region else {"stops"})  # interests → we can suggest
    res.ready = not required_missing and not any(q.field in blocking for q in res.questions)
    res.questions = sorted(res.questions, key=lambda q: q.field not in blocking)[:3]  # what we can't plan without comes first
