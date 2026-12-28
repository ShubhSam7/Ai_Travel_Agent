"""The kind of bus a line of text names must be the one in the plan: no "AC sleeper bus" for an ordinary state bus."""

from __future__ import annotations

import re
from typing import Any

_BETTER_BUS = re.compile(r"\b(?:(an?)\s+)?((?:overnight|direct|comfortable)\s+)?(?:(?:a/?c|air[- ]conditioned|semi[- ]?sleeper|sleeper|volvo|luxury|deluxe)[\s-]+)+(bus(?:es)?|coach(?:es)?)\b", re.I)


def picked(plan: Any, day: int | None = None) -> list[Any]:
    """The rides in the plan, or only those of the journeys under way on that day (0 = first)."""
    out = []
    for lg in plan.legs:
        away = day is None or lg.depart_day is None or lg.arrive_day is None or lg.depart_day <= day <= lg.arrive_day
        out += lg.pick.legs if lg.pick and away else []
    return out


def name_bus_right(text: str, legs: list[Any]) -> str:
    """Call it a plain "bus" when none of these rides is a sleeper. Text about no bus of the plan stays as it is."""
    buses = [x.operator for x in legs if x.mode.value == "bus"]
    if not buses or any(b != "ordinary" for b in buses):
        return text

    def plain(m: re.Match[str]) -> str:
        article, how, bus = m.groups()
        words = f"{how or ''}{bus}"
        if not article:
            return words[:1].upper() + words[1:] if m.group()[0].isupper() and m.start() == 0 else words
        return f"{article[0]}{'n' if words[0].lower() in 'aeiou' else ''} {words}"
    return _BETTER_BUS.sub(plain, text)
