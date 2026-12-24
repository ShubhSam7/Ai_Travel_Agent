"""When a journey really leaves and arrives. Every leg and every wait is added up here, so plans only use time that
exists. Times are minutes from midnight of the day the traveller sets out."""

from __future__ import annotations

import re
from typing import Any

DAY = 24 * 60
MORNING = 6 * 60  # assumed start (an estimate) when nothing on the journey has a timetable
NIGHT_FROM, NIGHT_TO = 21 * 60, 5 * 60  # no long road stretch is started between these, straight off a train or flight
CHANGE = 45  # at the station this long before a train, bus or ferry that isn't the first ride: queues, luggage, delays
AWAKE = 7 * 60, 21 * 60  # hours of the day a visit can be used in


def clock(minutes: int) -> str:
    return f"{minutes % DAY // 60:02d}:{minutes % 60:02d}"


def departs_at(leg: Any) -> int | None:
    m = re.search(r"(\d{1,2}):(\d\d)\s*$", leg.depart or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _next(at: int, time_of_day: int) -> int:
    """The first moment at or after `at` when the clock shows `time_of_day`."""
    return at + (time_of_day - at) % DAY


def _change(legs: list[Any], i: int) -> int:
    """Time to keep free before ride `i`. A flight's own time already has its hours at the airport, and a change of
    trains (a walk) already has the wait that was searched for."""
    return CHANGE if i and legs[i].mode.value in ("train", "bus", "ferry") and legs[i - 1].mode.value != "walk" else 0


def schedule(legs: list[Any], start: int = MORNING) -> list[tuple[int, int]]:
    """(leaves, arrives) for each leg."""
    timed = next((i for i, l in enumerate(legs) if departs_at(l) is not None), None)
    now = start
    if timed is not None:  # leave in time for the first timetabled service
        lead = sum((l.duration_min or 0) + _change(legs, i) for i, l in enumerate(legs[:timed])) + _change(legs, timed)
        now = departs_at(legs[timed]) - lead
        now %= DAY
    out: list[tuple[int, int]] = []
    for i, leg in enumerate(legs):
        mode, fixed, minutes = leg.mode.value, departs_at(leg), leg.duration_min or 0
        if mode == "walk" and i + 1 < len(legs) and departs_at(legs[i + 1]) is not None:
            out.append((now, now))  # a change of trains: the next train's departure sets the wait
            continue
        ready = now + _change(legs, i)
        leaves = ready
        if fixed is not None:
            leaves = _next(ready, fixed)
        elif (i and mode in ("bus", "cab") and minutes > 60 and legs[i - 1].mode.value in ("train", "flight")
              and (ready % DAY >= NIGHT_FROM or ready % DAY < NIGHT_TO)):
            leaves = _next(ready, MORNING)
        elif i and mode == "flight" and (ready % DAY >= NIGHT_FROM or ready % DAY < NIGHT_TO):
            leaves = _next(ready, NIGHT_TO)  # too late to check in for the day's last flight
        now = leaves + minutes
        out.append((leaves, now))
    return out


def span(legs: list[Any]) -> tuple[int, int] | None:
    """(leaves, arrives) for the whole journey."""
    times = schedule(legs)
    return (times[0][0], times[-1][1]) if times else None


def door_to_door(legs: list[Any]) -> int:
    s = span(legs)
    return s[1] - s[0] if s else 0


def awake(start: int, end: int) -> int:
    """Minutes between two moments that a visitor can use: the night doesn't count."""
    return sum(max(0, min(end, d * DAY + AWAKE[1]) - max(start, d * DAY + AWAKE[0])) for d in range(start // DAY, end // DAY + 1))


def latest_start(legs: list[Any]) -> int:
    """How late in the day the journey can start. A timetable fixes it; a drive can wait, as long as it ends by the evening."""
    s = span(legs)
    if not s or any(departs_at(l) is not None for l in legs):
        return s[0] if s else MORNING
    return max(s[0], AWAKE[1] - (s[1] - s[0]))
