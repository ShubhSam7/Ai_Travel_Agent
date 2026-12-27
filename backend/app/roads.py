"""A trip the traveller wants to make by road the whole way: can it be driven in the days they have, on roads that are
open then? Settled in code from real road distances, with the kindest numbers (nobody drives faster or longer than
this), so only what can't be done is refused."""

from __future__ import annotations

import asyncio
import calendar
import logging
import math
import re
from typing import Any

from backend.app import planner
from backend.app.models import Mode, TripPlan, TripRequest
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo

log = logging.getLogger("travel.roads")
DRIVE_H = 12     # hours at the wheel in a day: more than is sensible, so nothing that could work is ruled out
STOP_H = planner.REAL_TIME / 60  # waking hours to have in each place they stay
ISLANDS = ("Andaman", "Lakshadweep")

_CAR = r"(?:car|road|cab|taxi|bus|bike|motorbike|motorcycle|scooter|scooty|jeep|suv|van)"
_BY_ROAD = re.compile(rf"\bby\s+(?:(?:my|our|own)\s+)*{_CAR}\b|\b(?:gaa?di|sadak|{_CAR})\s+se\b|\broad\s?trip\s+from\b"
                      r"|(?<!\S)(?:कार|गाड़ी|गाड़ी|सड़क|सड़क|बाइक|बस)\s+से", re.I)
_OTHER = re.compile(r"\b(?:fly|flying|flights?|plane|by air|airport|trains?|railway)\b|ट्रेन|फ्लाइट", re.I)
_NOT = re.compile(r"\b(?:no|not|without|avoid\w*|never|instead of|hate|afraid of|scared of|don['’]?t|won['’]?t|can['’]?t)\s+(?:[\w'’]+\s+){0,4}$", re.I)
_NOT_AFTER = re.compile(r"^\s*(?:se\s+|से\s+)?(?:nahi\w*|mat\b|नहीं)", re.I)
_LOCAL = re.compile(r"\b(?:explor\w*|reachable|accessible|around|within|roam\w*|sightseeing|ghoom\w*)\b[^.,;·]{0,40}$", re.I)
_STYLE = re.compile(r"(?:^|· )Travel style:.*", re.S)  # the landing page adds this line; it isn't the traveller's


def _said(rx: re.Pattern, words: str) -> bool:
    """Said, and not ruled out ("not by car", "gaadi se nahi") or only meant for getting around there."""
    return any(not _NOT.search(words[:m.start()]) and not _NOT_AFTER.search(words[m.end():])
               and not (rx is _BY_ROAD and _LOCAL.search(words[:m.start()])) for m in rx.finditer(words))


def wanted(req: TripRequest) -> bool:
    """Did they ask to go by road all the way? A change made in the chat counts more than the first words. "Ladakh road
    trip" alone is no answer: many fly in and drive around there, and so may someone who also names a flight or train."""
    asked = [p for p in req.route_prefs if p.mode]
    if asked:
        return all(p.leg == "all" and not p.via and p.mode in (Mode.cab, Mode.bus) for p in asked)
    words = _STYLE.sub("", req.description or "")
    if _said(_OTHER, words):
        return False
    region = req.brief.region.name if req.brief and req.brief.region else ""
    names = [re.escape(n) for x in (req.origin, region, *(s.place for s in req.stop_list())) if (n := x.split(",")[0].strip())]
    drive = re.compile(rf"\b(?:drive|driving|self[- ]drive|road\s?trip)\s+(?:[\w'’]+\s+){{0,3}}?(?:from|to)\s+(?:{'|'.join(names)})\b", re.I)
    return _said(drive, words) or _said(_BY_ROAD, words)


async def cannot(req: TripRequest, home: Place, stops: list[Place], nights: list[int], month: int) -> dict[str, Any] | None:
    """Why the trip can't be made by road, or None when it can or nobody asked for that.
    {why, days: the fewest it takes, shut: the passes in the way}"""
    if not stops or not wanted(req):
        return None
    if island := next((p for p in stops if any(s in (p.state or "") for s in ISLANDS)), None):
        return {"why": f"Not possible by road: there is no road to {island.title}", "days": None, "shut": None}
    points = [home, *stops, home]
    try:
        legs = await asyncio.gather(*(geo.road_route(a, b, month=month) for a, b in zip(points, points[1:])))
    except Exception as e:  # noqa: BLE001 — this check must never sink a plan
        log.warning("road check failed: %s", e)
        return None
    hours, km = sum(x["drive_hours"] for x in legs), sum(x["distance_km"] for x in legs)
    need = math.ceil((hours + STOP_H * sum(n > 0 for n in nights)) / DRIVE_H)
    shut = next((x["closed"] for x in legs if x.get("closed")), None)
    last = planner.last_day(req, nights)
    have = last + 1 if last is not None else None
    are, name = "are" if shut and " and " in shut else "is", calendar.month_name[month]
    if have is not None and need > have:
        why = (f"Not possible by road in {have} day{'s' * (have > 1)}: the drive there and back is about {round(km, -1):,.0f} km, around "
               f"{hours:.0f} hours at the wheel, so it needs at least {need} days")
        why += f". {shut} {are} also usually shut in {name}" if shut else ""
    elif shut:
        why = f"Not possible by road in {name}: {shut} {are} usually shut, and no other open road is known"
    else:
        return None
    return {"why": why, "days": need, "shut": shut}


def not_by_road(plan: TripPlan) -> str | None:
    """They asked for the road and it can be done, but the plan goes another way: say so."""
    other = [lg for lg in plan.legs if lg.pick and {x.mode for x in lg.pick.legs} & {Mode.flight, Mode.train}]
    if not other or not wanted(plan.request):
        return None
    how = ", ".join(f"{planner.kind(lg.pick)} from {lg.from_name.split(',')[0]} to {lg.to_name.split(',')[0]}" for lg in other)
    return f"You asked to go by road, but this plan takes the {how}. Check that this suits you."
