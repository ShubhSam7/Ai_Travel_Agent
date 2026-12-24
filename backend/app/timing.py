"""What a text may say about when the traveller arrives, leaves and has free days. The times come from the plan;
a sentence that says something else is false and never reaches the traveller."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import timeline
from .models import TripPlan

_ARRIVE = re.compile(r"\b(?:arriv\w*|reach(?:es|ed|ing)?|get(?:s|ting)?\s+(?:in|to|into|home|back)|land(?:s|ed|ing)?|check(?:s|ing)?[\s-]?in|pahunch\w*)\b|पहुँच|पहुंच", re.I)
_LEAVE = re.compile(r"\b(?:leav\w+|depart\w*|set(?:s|ting)?\s+(?:off|out)|head(?:s|ing)?\s+(?:home|back|out|off)|return(?:s|ing)?)\b", re.I)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b|\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)", re.I)
_DAY = re.compile(r"\bday\s*(\d{1,2})\b", re.I)
_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\b|\b(\d{1,2}):(\d\d)\b", re.I)
_PART = re.compile(r"\b(morning|afternoon|evening|night)\b", re.I)
_PARTS = {"morning": (4, 12), "afternoon": (12, 17), "evening": (16, 21), "night": (19, 29)}
_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_COUNT = rf"\b(\d{{1,2}}|{'|'.join(_WORDS)})\s+"
_FREE_DAYS = re.compile(_COUNT + r"(?:[\w-]+,?\s+){0,2}?(?:relax\w*|full|whole|free|leisurely|quiet|entire|slow|easy)\s+(?:[\w-]+\s+)?days\b", re.I)
_NIGHTS = re.compile(_COUNT + r"(?:[\w-]+\s+)?nights?\b", re.I)
_HOURS = re.compile(r"\b(\d{2,3})(?:\.\d)?[\s\u2011-]*(?:h|hrs?|hours?)\b", re.I)  # 10 and up: a day trip has its own times
_RIDE = re.compile(r"\b(?:bus|train|flight|fly|travel\w*|journey\w*|ride|road|route|drive|transit)\b", re.I)
_COMPARED = re.compile(r"\b(?:than|compared|instead|sav(?:es?|ing)|versus|vs|cheaper|slower|alternative|other)\b", re.I)
_CHECK_IN = re.compile(r"\b(?:check(?:ing)?[\s-]?in|arrive in|settle in)\b", re.I)
_LOOK_AROUND = re.compile(r"\b(?:explor\w+|stroll\w*|sightsee\w*|visit\w*|wander\w*)\b", re.I)
SLACK = 45  # minutes; "about 5 am" is fine for 05:20


@dataclass
class _Moment:
    day: int
    at: int  # minutes past midnight


def _short(name: str) -> str:
    return name.split(",")[0].split(" (")[0].strip()


def _moments(plan: TripPlan) -> tuple[list[_Moment], list[_Moment], dict[str, list[_Moment]], dict[str, list[_Moment]]]:
    """(every arrival, every departure, arrivals by place, departures by place), changes on the way included."""
    arrive, leave, arrive_at, leave_from = [], [], {}, {}
    split = lambda t: _Moment(*divmod(t, timeline.DAY))  # noqa: E731
    for lg in plan.legs:
        if lg.pick is None or lg.depart_day is None or not lg.pick.legs:
            continue
        times = timeline.schedule(lg.pick.legs)
        zero = (lg.depart_day - times[0][0] // timeline.DAY) * timeline.DAY
        times = [(a + zero, b + zero) for a, b in times]
        arrive += [split(b) for _, b in times]
        leave += [split(a) for a, _ in times]
        arrive_at.setdefault(_short(lg.to_name).lower(), []).append(split(times[-1][1]))
        leave_from.setdefault(_short(lg.from_name).lower(), []).append(split(times[0][0]))
    return arrive, leave, arrive_at, leave_from


def _minutes(m: re.Match) -> int:
    if m.group(4):
        return int(m.group(4)) * 60 + int(m.group(5))
    return (int(m.group(1)) % 12 + 12 * (m.group(3).lower() == "p")) * 60 + int(m.group(2) or 0)


def _near(text: str, verb: re.Match, what: re.Pattern) -> re.Match | None:
    """The one that belongs to the verb: right after it, else just before it."""
    after = re.split(r"[;,.](?:\s|$)|\b(?:and|then|before|after)\b", text[verb.end():], maxsplit=1)[0]
    before = text[max(0, verb.start() - 30):verb.start()]
    return what.search(after) or next(iter(reversed(list(what.finditer(before)))), None)


def _wrong_length(plan: TripPlan, text: str) -> bool:
    """Gives a long journey a length that no ride, way or whole trip in the plan has. Comparing with a route that wasn't
    picked is fine."""
    if not _RIDE.search(text) or _COMPARED.search(text):
        return False
    picks = [lg.pick for lg in plan.legs if lg.pick]
    if not picks or any(not x.duration_min for o in picks for x in o.legs):
        return False
    whole = [o.duration_min for o in picks]
    real = [x.duration_min for o in picks for x in o.legs] + whole + [sum(x.duration_min for x in o.legs) for o in picks] + [sum(whole)]
    return any(all(abs(int(m.group(1)) * 60 - r) > max(75, r * 0.08) for r in real) for m in _HOURS.finditer(text))


def says_wrong_time(plan: TripPlan, text: str) -> bool:
    """The text gives an arrival, a departure, a journey length, or a number of free days or nights the plan doesn't have."""
    if _wrong_length(plan, text):
        return True
    count = lambda m: int(m.group(1)) if m.group(1).isdigit() else _WORDS[m.group(1).lower()]  # noqa: E731
    free = sum(not d.title.startswith(("Travel to ", "On the way", "Head home", "Arrive ")) for d in plan.days)
    nights = [s.nights for s in plan.stops]
    if any(count(m) > free for m in _FREE_DAYS.finditer(text)) or any(count(m) > sum(nights) for m in _NIGHTS.finditer(text)):
        return True
    arrive, leave, arrive_at, leave_from = _moments(plan)
    start = plan.request.start_date
    for verb, moments, places in ((_ARRIVE, arrive, arrive_at), (_LEAVE, leave, leave_from)):
        for v in verb.finditer(text) if moments else ():
            named = [p for p in places if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text[v.start():v.end() + 40].lower())]
            if re.search(r"\bhome\b", text[v.start():v.end() + 12], re.I):
                named = [_short(plan.legs[-1].to_name if verb is _ARRIVE or "head" not in v.group().lower() else plan.legs[-1].from_name).lower()]
            date, day, clock, part = (_near(text, v, x) for x in (_DATE, _DAY, _CLOCK, _PART))
            if not (named or date or day):
                continue  # "reach the monastery by 9 am" is about a sight, not the journey
            options = [m for p in named for m in places.get(p, [])] or moments
            if date and start:
                n, month = (date.group(1), date.group(2)) if date.group(1) else (date.group(4), date.group(3))
                options = [m for m in options if (d := start.toordinal() + m.day) and type(start).fromordinal(d).day == int(n)
                           and type(start).fromordinal(d).month == _MONTHS.index(month.lower()[:3]) + 1]
            if day:
                options = [m for m in options if m.day + 1 == int(day.group(1))]
            if clock:
                off = lambda m: abs((m.at - _minutes(clock) + 720) % 1440 - 720)  # noqa: E731, B023
                options = [m for m in options if off(m) <= SLACK]
            elif part:
                a, b = (h * 60 for h in _PARTS[part.group(1).lower()])
                options = [m for m in options if a - SLACK <= m.at <= b + SLACK or a - SLACK <= m.at + timeline.DAY <= b + SLACK]
            if not options:
                return True
    return False


def too_early(plan: TripPlan, day: int, text: str) -> bool:
    """Has the traveller checking in or looking around on a day (0 = first) that ends before they reach the next place.
    A day with an evening departure still has time to look around first."""
    for lg in plan.legs:
        if lg.arrive_day is not None and lg.depart_day <= day < lg.arrive_day:
            moving = day > lg.depart_day or lg.depart_time < "12:00"
            return bool(_CHECK_IN.search(text) or moving and _LOOK_AROUND.search(text))
    return False


def line(plan: TripPlan) -> str:
    """When the trip really reaches each stop and gets home."""
    when = lambda lg: f"{lg.arrive_time} on " + (f"{plan.request.start_date.fromordinal(plan.request.start_date.toordinal() + lg.arrive_day):%a %d %b}"  # noqa: E731
                                                 if plan.request.start_date else f"Day {lg.arrive_day + 1}")
    legs = [lg for lg in plan.legs if lg.arrive_day is not None]
    said = [f"you reach {_short(lg.to_name)} about {when(lg)}" for lg in legs if lg is not plan.legs[-1]]
    if legs and legs[-1] is plan.legs[-1]:
        said.append(f"you get home about {when(legs[-1])}")
    return f"Travel times: {', '.join(said)}." if said else ""
