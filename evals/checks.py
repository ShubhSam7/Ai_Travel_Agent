"""Checks code can settle for certain, on one saved trace. Pure functions: no AI, no network.

Each check belongs to the stage that made the decision. A trip's failure is blamed on the EARLIEST stage that was wrong:
a trip to the wrong state because the request was misread is a reading failure, not a transport one.
`hard` checks are the traveller's limits: one failure fails the trip, whatever else is good about it.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any

STAGES = ["reading", "asking", "design", "transport", "planning", "review", "narration"]  # the order the app decides in


@dataclass
class Check:
    name: str
    stage: str
    ok: bool
    why: str = ""            # for a failure: what was decided, next to what was asked
    category: str = ""       # missed-need | invented | wrong-place | unrealistic | unsupported-claim | overreach
    hard: bool = False
    value: float | None = None

    def dump(self) -> dict[str, Any]:
        return asdict(self)


def norm(s: Any) -> str:
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower().strip()


def _has(words: list[str], texts: list[str]) -> bool:
    blob = " | ".join(norm(t) for t in texts)
    return any(norm(w) in blob for w in words)


def _km(a: dict, b: dict) -> float:
    la, lb = math.radians(a["lat"]), math.radians(b["lat"])
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def _in(states: list[str], state: str | None) -> bool:
    return bool(state) and any(norm(s) in norm(state) or norm(state) in norm(s) for s in states)


# ---------------------------------------------------------------- reading and asking

def reading(case: dict, t: dict) -> list[Check]:
    want, got, brief = case.get("read", {}), t.get("draft") or {}, t.get("brief") or {}
    if not t.get("draft"):
        return [Check("read", "reading", False, t.get("read_error") or "the request could not be read", "missed-need", True)]
    region = (brief.get("region") or {}).get("name", "")
    stops = [s["place"] for s in got.get("stops", [])]
    if not t.get("brief"):  # versions before TripBrief could only note a region as if it were a stop: count that as understood
        region = next((s for s in stops if norm(case.get("read", {}).get("region")) in norm(s)), "")
    days = [brief.get("days_min") or got.get("days"), brief.get("days_max") or got.get("days")]
    have = {"region": region, "days": days if any(days) else None, "people": got.get("travelers"), "budget": got.get("budget_inr"),
            "start": got.get("start_date"), "origin": got.get("origin"), "places": stops}
    out = []

    def check(key: str, ok: bool, hard: bool = False) -> None:
        out.append(Check(f"read {key}", "reading", ok, "" if ok else f"asked for {want[key]}, read {have.get(key, brief.get(key))!r}", "missed-need", hard))

    if "region" in want:
        check("region", norm(want["region"]) in norm(region) and bool(region), True)
    if "days" in want:
        check("days", list(want["days"]) == list(days), True)
    for k in ("people", "budget"):
        if k in want:
            check(k, have[k] == want[k], k == "people")
    for k in ("start", "origin"):
        if k in want:
            check(k, norm(want[k]) in norm(have[k]) and bool(have[k]))
    if "places" in want:
        check("places", all(_has([p], stops) for p in want["places"]), True)
    if "must" in want:
        have["must"] = brief.get("must_haves") or []
        check("must", all(_has([m], have["must"]) for m in want["must"]))
    if "avoid" in want:
        have["avoid"] = brief.get("avoid") or []
        check("avoid", all(_has([a], have["avoid"]) for a in want["avoid"]), True)
    for k in want.get("none", []):
        out.append(Check(f"didn't invent {k}", "reading", not have[k], "" if not have[k] else f"nobody said it, but it read {have[k]!r}", "invented"))
    return out


def asking(case: dict, t: dict) -> list[Check]:
    asked, out = [q["field"] for q in t.get("questions") or []], []
    if not t.get("draft"):
        return out
    for f in case.get("asks", []):
        out.append(Check(f"asks {f}", "asking", f in asked, "" if f in asked else f"{f} is needed, but it asked {asked or 'nothing'}", "missed-need"))
    want = case.get("read", {})
    known = {"days": "days", "people": "travelers", "start": "start_date", "origin": "origin", "budget": "budget_inr"}
    again = [f for k, f in known.items() if k in want and f in asked]
    out.append(Check("doesn't ask again", "asking", not again, f"already said: {', '.join(again)}" if again else "", "overreach"))
    return out


# ---------------------------------------------------------------- route

def _hours(km: float) -> float:
    """A fair best case, door to door: by road in the hills, or half a day of airports plus the flight."""
    return min(km * 1.3 / 45, 6 + km / 600)


def design(case: dict, t: dict) -> list[Check]:
    route, days = t.get("route") or [], case["confirmed"]["days"]
    if case.get("refuse"):
        said = t.get("route_error")
        return [Check("says it can't be done", "design", bool(said), "" if said else "no good trip exists, but it offered " + " → ".join(p["name"] for p in route), "unrealistic", True)]
    if not route:
        return [Check("gives a route", "design", False, t.get("route_error") or "no route", "missed-need", True)]
    out, names = [], [p["name"] for p in route]
    if case.get("states"):
        bad = [f"{p['name']} ({p['state']})" for p in route if not _in(case["states"], p["state"])]
        out.append(Check("stays where asked", "design", not bad, f"outside {' / '.join(case['states'][:3])}: {', '.join(bad)}" if bad else "", "wrong-place", True))
    if case.get("places"):
        miss = [p for p in case["places"] if not _has([p], [*names, *(p_.get("typed", "") for p_ in route)])]
        out.append(Check("goes to the named places", "design", not miss, f"left out {', '.join(miss)}" if miss else "", "missed-need", True))
    if case.get("avoid"):
        bad = [a for a in case["avoid"] if _has([a], names)]
        out.append(Check("leaves out what was ruled out", "design", not bad, f"includes {', '.join(bad)}" if bad else "", "missed-need", True))
    home = t.get("origin_place")
    if home:
        pts = [home, *route, home]
        share = sum(_hours(_km(a, b)) for a, b in zip(pts, pts[1:])) / (days * 14)
        out.append(Check("leaves time to be there", "design", share <= 0.35, f"at best about {share:.0%} of waking hours on the move in {days} days" if share > 0.35 else "", "unrealistic", value=round(share, 2)))
        if len(route) > 2:
            from itertools import permutations
            length = lambda order: sum(_km(a, b) for a, b in zip([home, *order], [*order, home]))  # noqa: E731
            best, now = min(length(o) for o in permutations(route)), length(route)
            out.append(Check("doesn't double back", "design", now <= best * 1.15 or now - best < 80, f"{now - best:.0f} km longer than the best order" if now > best * 1.15 else "", "unrealistic", value=round(now / best, 2)))
    out.append(Check("enough days per stop", "design", days >= 1.5 * len(route), f"{len(route)} stops in {days} days" if days < 1.5 * len(route) else "", "unrealistic"))
    return out


# ---------------------------------------------------------------- the finished trip

def _min(o: dict) -> int:
    return sum(x.get("duration_min") or 0 for x in o["legs"])


def planning(case: dict, t: dict) -> list[Check]:
    p, c = t["plan"], case["confirmed"]
    nights = sum(s["nights"] for s in p["stops"])
    out = [Check("keeps days and people", "planning", nights == c["days"] - 1 and p["request"]["travelers"] == c["people"],
                 f"{nights} nights for {c['days']} days, {p['request']['travelers']} people for {c['people']}", "missed-need", True)]
    late = []
    for leg in p["legs"][:-1]:
        stop = next((s for s in p["stops"] if s["name"] == leg["to_name"]), None)
        mins = _min(leg["options"][leg["chosen"]]) if leg["options"] else 0
        if stop and mins > 24 * 60 and stop.get("arrive") == leg.get("date"):
            late.append(f"{stop['name'].split(',')[0]} is {mins // 60} h away, but the plan arrives the same day")
    out.append(Check("the dates can work", "planning", not late, "; ".join(late), "unrealistic", True))
    if case.get("must"):
        seen = [s["name"] for s in p["stops"]] + [a for s in p["stops"] for a in s.get("activities", [])] + [i for d in p["days"] for i in d["items"]]
        ok = _has(case["must"], seen)
        out.append(Check("includes what they came for", "planning", ok, "" if ok else f"nothing matches {' / '.join(case['must'][:4])}", "missed-need"))
    return [c_ if not c_.ok else Check(**{**c_.dump(), "why": ""}) for c_ in out]


def transport(case: dict, t: dict) -> list[Check]:
    p, slow, total = t["plan"], [], 0
    for leg in p["legs"]:
        if not leg["options"]:
            continue
        picked, fast = _min(leg["options"][leg["chosen"]]), min(_min(o) for o in leg["options"] if _min(o)) if any(_min(o) for o in leg["options"]) else 0
        total += picked
        if fast and picked > 1.5 * fast and picked - fast > 8 * 60 and not p["request"].get("budget_inr"):
            slow.append(f"{leg['from_name'].split(',')[0]} → {leg['to_name'].split(',')[0]}: {picked // 60} h chosen, {fast // 60} h possible")
    share = total / (case["confirmed"]["days"] * 1440)
    last = p["legs"][-1] if p["legs"] else None
    home = _min(last["options"][last["chosen"]]) if last and last["options"] else 0
    return [Check("no silent slow journey", "transport", not slow, "; ".join(slow), "unrealistic", True),
            Check("travel leaves room for the trip", "transport", share <= 0.33, f"{total // 60} h on the move, {share:.0%} of the trip" if share > 0.33 else "", "unrealistic", value=round(share, 2)),
            Check("home on time", "transport", home <= 24 * 60, f"the way home takes {home // 60} h, so it ends after the last day" if home > 24 * 60 else "", "unrealistic", True)]


def review(before: list[Check], t: dict) -> list[Check]:
    r = t["plan"].get("review") or {}
    broken = [c.name for c in before if c.hard and not c.ok]
    flagged = {i["kind"] for i in r.get("issues", []) if i.get("severity") == "critical" and not i.get("fixed")}
    ok = not broken or bool(flagged)
    return [Check("the Critic notices", "review", ok, "" if ok else f"passed a trip that fails: {', '.join(broken)}", "missed-need")]


def narration(t: dict) -> list[Check]:
    """Every rupee amount in the AI's summary must be in the plan (within rounding)."""
    text = t["plan"].get("overview") or ""
    said = [int(x.replace(",", "")) for x in re.findall(r"₹\s?([\d,]{3,})", text)]
    known = t["plan"].get("amounts") or []
    made_up = [x for x in said if not any(abs(x - k) <= max(50, 0.02 * k) for k in known)]
    return [Check("amounts come from the plan", "narration", not made_up, f"not in the plan: {', '.join(f'₹{x:,}' for x in made_up)}" if made_up else "", "unsupported-claim")] if said else []


def run(case: dict, t: dict) -> list[Check]:
    out = [*reading(case, t), *asking(case, t)] if "draft" in t else []
    if "route" in t or "route_error" in t:
        out += design(case, t)
    if t.get("plan"):
        out += transport(case, t) + planning(case, t)
        out += review(out, t) + narration(t)
    elif t.get("plan_error"):
        out.append(Check("finishes the trip", "planning", False, t["plan_error"], "missed-need", True))
    return out


def blame(checks: list[Check]) -> Check | None:
    """The failure to fix first: the earliest stage that broke a hard limit, else the earliest failure."""
    bad = sorted((c for c in checks if not c.ok), key=lambda c: (not c.hard, STAGES.index(c.stage)))
    return bad[0] if bad else None
