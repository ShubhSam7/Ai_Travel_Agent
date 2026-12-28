"""What AI-written lines may suggest on the trip's dates. `safety` keeps closed and unsafe places out of the plan; this
keeps them out of the words: no hike when hiking is shut, no snowed-in pass, and in a mountain winter no outing to a
place the plan doesn't list, because nothing shows that its road is open. Saying that something is shut stays."""

from __future__ import annotations

import calendar
import re
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from backend.app import safety
from mcp_servers.common.knowledge import load_yaml

ACTIVITY = {
    "trekking": re.compile(
        r"(?<!price )(?<!fare )(?<!food )(?<!heritage )(?<!art )\b(?:treks?|trekking|hik(?:e|es|ing)|trails?|camping)\b"
        r"(?!\s+(?:shoes?|boots?|poles?|gear|socks|pants|trousers|jackets?|bags?|mix|permits?|season)\b)|ट्रेक|ट्रैकिंग|हाइक|हाईक", re.I),
    "water": re.compile(r"\b(?:rafting|scuba|snorkel\w*|kayak\w*|parasail\w*|jet[- ]ski\w*|banana boats?|water ?sports?|sea swim\w*)\b|राफ्टिंग", re.I),
}
WORDS = {"trekking": "hiking, trekking and camping", "water": "water sports"}

_NOT_OK = r"not\s+(?:\w+\s+)?(?:safe|possible|advis\w+|recommended|suitable|open|the\s+(?:time|season|month)|a\s+good\s+\w+)"
_NOT_BEFORE = re.compile(rf"(?:\b(?:avoid\w*|skip\w*|limit(?:s|ing)|no|don['’]?t|do\s+not|never|without|instead\s+of|rather\s+than|cannot|can['’]?t|{_NOT_OK})\b"
                         r"(?:[\s,]+[\w’']+){0,4}[\s,(]*)$", re.I)
_NOT_AFTER = re.compile(rf"^[^.;!?।\n]{{0,80}}?(?:\b(?:closed|shut|unsafe|dangerous|suspended|banned|limited|blocked|cut\s+off|under\s+snow|snowed\s+in|inaccessible|"
                        rf"out\s+of\s+(?:reach|season)|off[- ]limits|{_NOT_OK}|avoided|aren['’]?t|isn['’]?t|band|mat|nahi|nahin)\b|बंद|मत\s|नहीं|न\s+कर)", re.I)
_CONDITION = re.compile(r"\b(?:if|unless|but|though|although|agar|lekin|otherwise)\b|अगर|लेकिन", re.I)

# "visit Langza", "a drive up to Hikkim", "nearby villages like Langza and Komic", "Kaza se Langza jao"
_NAME = r"[A-Z][\w’'-]*(?:\s+[A-Z][\w’'-]*)*"
_LIST = rf"(?:the\s+)?({_NAME}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+|\s*&\s*|\s*/\s*)(?:the\s+)?{_NAME})*)"
OUTING = [re.compile(p) for p in (
    rf"\b(?i:visit(?:ing)?|explor(?:e|ing)|(?:trips?|drives?|driv(?:e|ing)|rides?|riding|walks?|walking|outings?|excursions?|detours?|jaunts?|cabs?|taxis?|jeeps?|bus|hop|head(?:ing)?|go|going)"
    rf"\s+(?:(?:out|up|over|down|across)\s+)?to)\s+(?i:(?:nearby|high|remote|ancient|beautiful|scenic|quiet|snowy|famous)\s+)*(?i:villages?\s+(?:of\s+)?)?{_LIST}",
    rf"\b(?i:villages?|hamlets?|places?|spots?|sights?|hikes?|walks?|trips?|outings?|drives?|nearby|monaster(?:y|ies)|lakes?|viewpoints?)\b[^.!?\n]{{0,15}}?"
    rf"(?i:\blike\b|\bsuch\s+as\b|\bincluding\b|\be\.g\.,?|\bof\b)\s*{_LIST}",
    rf"(?<=\w\s)({_NAME})\s+(?i:gh?oom\w*|ghum\w*|jao|jaa\w*|jaye\w*|jaiye|dekh\w*|visit\s+kar\w*)\b",
)]
# Not a place, or a place in town that needs no mountain road.
_IN_TOWN = re.compile(r"\b(?:caf[eé]s?|restaurants?|dhabas?|kitchen|bakery|bazaa?r|market|mall|hotels?|hostel|homestay|guest\s?house|hospital|station|airport)\b", re.I)
_PLAIN = frozenset("""old new upper lower main local great little village villages valley lake lakes river monastery monasteries gompa temple temples fort palace
    museum pass peak point viewpoint national park wildlife sanctuary waterfall falls town road bridge himalaya himalayas himalayan tibetan buddhist
    hindu sikh indian spitian ladakhi kashmiri himachali kinnauri pahari garhwali kumaoni sikkimese british unesco atm day""".split())
_MONTH = re.compile(rf"\b(?:{'|'.join(calendar.month_name[1:])})\b")


class Spot(NamedTuple):
    name: str
    state: str
    month: int


def spot(label: str, month: int) -> Spot:
    """From a stop's label: "Spiti (Kaza), Himachal Pradesh"."""
    name, *rest = [x.strip() for x in label.split(",")]
    return Spot(name, rest[-1] if rest else "", month)


def _snowy(s: Spot) -> bool:
    return s.month in safety.WINTER and s.state in safety.MOUNTAIN_STATES


def _said_shut(text: str, start: int, end: int) -> bool:
    after = _NOT_AFTER.match(text[end:])
    return bool(_NOT_BEFORE.search(text[:start]) or (after and not _CONDITION.search(after.group())))


def _words(name: str) -> list[str]:
    return [w for w in re.findall(r"\w+", re.sub(r"['’]s\b", "", name).lower()) if w not in _PLAIN]


def _strange(text: str, known: str) -> bool:
    """Sends the traveller to a place that isn't in the plan."""
    have = set(re.findall(r"\w+", known.lower()))
    for rx in OUTING:
        for m in rx.finditer(text):
            if _said_shut(text, m.start(), m.end()) or _IN_TOWN.search(text[m.start():m.end() + 14]):
                continue
            for name in re.split(r"\s*[,&/]\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+", m.group(1)):
                words = _words(re.sub(r"^the\s+", "", name))
                if words and not have & set(words):
                    return True
    return False


def unsafe(text: str, spots: list[Spot], open_: Iterable[str] = (), known: str | None = None) -> bool:
    """One sentence that suggests something shut or unsafe at `spots`. `open_`: activities checked as open on these dates.
    `known`: the names in the plan; without it, places the plan doesn't list are not looked for."""
    low = text.lower()
    named = [s for s in spots if any(n.lower() in low for n in re.findall(r"[^()]+", s.name) if n.strip())]
    spots = named or spots
    rest = text
    for name in open_:  # "Morning: Nag Tibba trek", when that trek is open
        rest = re.sub(re.escape(name), " ", rest, flags=re.I)
    other = [list(calendar.month_name).index(m) for m in _MONTH.findall(text)]
    for interest, rx in ACTIVITY.items():
        shut = [s for s in spots if safety.interest_shut(interest, s.state, s.month)]
        if any(not any(m != s.month and not safety.interest_shut(interest, s.state, m) for m in other) for s in shut) \
                and any(not _said_shut(rest, m.start(), m.end()) for m in rx.finditer(rest)):
            return True
    snowy = any(map(_snowy, spots)) and not any(m not in safety.WINTER for m in other)
    return snowy and known is not None and _strange(text, known)


def _at(plan: Any, day: int | None) -> list[Spot]:
    """The stops a line is about: the one slept at that day (0 = first), else all of them."""
    start = plan.request.start_date
    out = [spot(s.name, m) for s in plan.stops if (m := s.arrive.month if s.arrive else start.month if start else s.season.month if s.season else 0)]
    if day is None or day >= len(plan.days) or not (date := plan.days[day].date) or len(out) != len(plan.stops):
        return out
    here = [k for k, s in enumerate(plan.stops) if s.arrive and s.arrive <= date]
    return [out[here[-1]]] if here else out


def _known(plan: Any) -> str:
    """Every name the plan itself has: stops, journeys, open sights, stays and the season's easier ideas elsewhere."""
    legs = [x for lg in plan.legs for o in lg.options for x in o.legs]
    return " ".join([
        plan.request.origin or "", *(f"{s.name} {' '.join(a.name for a in s.activities if a.season_ok)} {' '.join(x.name for x in s.stays)}" for s in plan.stops),
        *(f"{x.from_place} {x.to_place} {x.operator or ''} {x.notes or ''}" for x in legs), *(o.via or "" for lg in plan.legs for o in lg.options),
        *(i.text for i in plan.ideas), *(f"{d['name']} {d.get('place', '')} {d['state']}" for d in load_yaml("destinations.yaml") if not d.get("high"))])


def checker(plan: Any, found: list[str] | None = None) -> Callable[..., bool]:
    """`bad(sentence, day=None)` for this plan. `found`: open places a tool looked up since (it may grow)."""
    known, found = _known(plan), found if found is not None else []
    open_ = [a.name for s in plan.stops for a in s.activities if a.season_ok]
    points = [(s.lat, s.lon) for s in plan.stops]
    spots = {d: _at(plan, d) for d in (None, *range(len(plan.days)))}
    shut = safety.shut_near(points, spots[None][0].month) if spots[None] else []

    def bad(text: str, day: int | None = None) -> bool:
        return safety.wrongly_open(text, shut) or unsafe(text, spots.get(day, spots[None]), [*open_, *found], f"{known} {' '.join(found)}")
    return bad


def season_line(plan: Any) -> str | None:
    """What isn't safe on these dates, for the traveller and for the model."""
    spots = _at(plan, None)
    for interest in ACTIVITY:
        if shut := [s for s in spots if safety.interest_shut(interest, s.state, s.month)]:
            where = " and ".join(dict.fromkeys(s.name for s in shut))
            snow = any(map(_snowy, shut))
            return (f"Season check: {WORDS[interest]} are usually closed or unsafe around {where} in {calendar.month_name[shut[0].month]}."
                    + (" Snow can also cut off places this plan doesn't list, so ask locally before you go." if snow else ""))
    return None
