"""Winter safety. Every activity is marked with its open months, altitude and difficulty, and unsuitable ones are
dropped before any model sees them. In cold months, a mountain place whose access we don't know is left out.
Roads over a mountain pass that is shut in the travel month are found here too, so they are never offered."""

from __future__ import annotations

import re
from typing import Any

from mcp_servers.common.geocode import Place, haversine_km
from mcp_servers.common.knowledge import load_yaml

CATEGORY_TO_INTEREST = {"water": "water", "trek": "trekking", "adventure": "adventure"}
DIFFICULTY = {"trek": "hard", "adventure": "moderate", "water": "moderate", "nature": "moderate"}  # rough, from the kind of activity
WINTER = {12, 1, 2, 3}
HIGH_WINTER = {11, 4}  # winter lasts longer high up
HIGH_M, VERY_HIGH_M, FOOTHILL_M = 2500, 3000, 1500
MOUNTAIN_STATES = ("Himachal Pradesh", "Uttarakhand", "Ladakh", "Jammu and Kashmir", "Sikkim", "Arunachal Pradesh")

PASS_KM = 2  # a road this close to a pass goes over it (the Atal Tunnel road stays 9 km from Rohtang)


def _unsafe(a: Any, state: str, month: int) -> str | None:
    closed = load_yaml("seasons.yaml")["regions"].get(state, {}).get("closed", {})
    interest = CATEGORY_TO_INTEREST.get(a.category)
    if interest and month in closed.get(interest, []):
        return f"{a.category} is usually closed or unsafe in this month"
    if month in (a.closed_months or []):
        return "not open in this month"
    height, mountains = a.altitude_m, state in MOUNTAIN_STATES
    if a.open_months:
        if month in a.open_months:
            return None
        if mountains and month in WINTER | HIGH_WINTER:  # outside its known months, and it may be under snow
            return "winter access unknown"
    cold = month in WINTER or (month in HIGH_WINTER and height is not None and height >= VERY_HIGH_M)
    if not cold:
        return None
    if height is None:
        return "winter access unknown" if mountains else None
    if height >= HIGH_M or (mountains and height >= FOOTHILL_M and a.difficulty != "easy"):
        return "winter access unknown at this height"
    return None


def mark(acts: list, state: str | None, month: int) -> None:
    """Fill in difficulty and set `season_ok` / `season_note` on each activity."""
    for a in acts:
        a.difficulty = a.difficulty or DIFFICULTY.get(a.category, "easy")
        if reason := _unsafe(a, state or "", month):
            a.season_ok, a.season_note = False, reason


TREKS = re.compile(r"\b(treks?|trekking|hik(?:e|es|ing)|trails?|camping)\b", re.I)
SAYS_SHUT = re.compile(r"\b(clos(?:ed?|es|ing|ure)|shut|snow\w*|block(?:ed|s)?|not|no|never|avoid|unsafe|inaccessible|until|reopens?|cannot|can['’]?t|won['’]?t|isn['’]?t|"
                       r"aren['’]?t|band|nahi|mat)\b", re.I)


def interest_shut(interest: str, state: str | None, month: int) -> bool:
    """Whether that kind of activity is usually closed or unsafe there in that month."""
    closed = load_yaml("seasons.yaml")["regions"].get(state or "", {}).get("closed", {})
    return month in closed.get(interest, []) or (interest == "trekking" and month in WINTER and state in MOUNTAIN_STATES)


def link_in_season(interest: str, title: str, state: str | None, month: int) -> bool:
    """A web page is worth showing when what it is about can be done in that month."""
    return not (interest_shut(interest, state, month) or (interest_shut("trekking", state, month) and TREKS.search(title)))


def shut_near(points: list[tuple[float, float]], month: int, km: float = 150) -> list[str]:
    """Passes and places snowed in that month within reach of the trip."""
    know = load_yaml("seasons.yaml")
    return [p["name"] for p in [*know["passes"], *know["snowed_in"]] if month in p["closed"]
            and any(haversine_km(*p["at"], *q) <= km for q in points)]


def wrongly_open(text: str, shut: list[str]) -> bool:
    """Names a shut place without saying that it is shut."""
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I) for n in shut) and not SAYS_SHUT.search(text)


def shut_passes(a: Place, b: Place, month: int | None) -> list[dict[str, Any]]:
    """Passes shut in `month` that a road from `a` to `b` could plausibly cross. Empty for most trips."""
    direct = haversine_km(a.lat, a.lon, b.lat, b.lon)
    return [p for p in load_yaml("seasons.yaml")["passes"] if month in p["closed"]
            and haversine_km(a.lat, a.lon, *p["at"]) + haversine_km(*p["at"], b.lat, b.lon) <= direct * 1.5 + 100]


def shut_on_road(path: list[tuple[float, float]] | None, a: Place, b: Place, month: int | None) -> dict[str, Any] | None:
    """The first shut pass this road goes over. `path` is its (lat, lon) line; when no router could give one, a pass
    that lies right between the two places counts, because we can't show that the road avoids it."""
    for p in shut_passes(a, b, month):
        if path:
            if min(haversine_km(*p["at"], *q) for q in path) <= PASS_KM:
                return p
            continue
        direct = haversine_km(a.lat, a.lon, b.lat, b.lon)
        to_a, to_b = haversine_km(a.lat, a.lon, *p["at"]), haversine_km(*p["at"], b.lat, b.lon)
        if min(to_a, to_b) <= PASS_KM or (not p.get("bypassed") and to_a + to_b <= direct * 1.15 and max(to_a, to_b) < direct):
            return p
    return None
