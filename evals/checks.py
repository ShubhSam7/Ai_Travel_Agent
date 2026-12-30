"""Checks code can settle for certain, on one saved trace. Pure functions: no AI, no network.

Each check belongs to the stage that made the decision. A trip's failure is blamed on the EARLIEST stage that was wrong:
a trip to the wrong state because the request was misread is a reading failure, not a transport one.
`hard` checks are the traveller's limits: one failure fails the trip, whatever else is good about it.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any

STAGES = ["reading", "asking", "design", "transport", "planning", "review", "narration", "chat"]  # the order the app decides in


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
    have = {"region": region, "days": days if any(days) else None, "people": got.get("travelers"), "budget": got.get("budget_inr"), "month": brief.get("month"),
            "start": got.get("start_date"), "origin": got.get("origin"), "places": stops}
    out = []

    def check(key: str, ok: bool, hard: bool = False) -> None:
        out.append(Check(f"read {key}", "reading", ok, "" if ok else f"asked for {want[key]}, read {have.get(key, brief.get(key))!r}", "missed-need", hard))

    if "region" in want:
        check("region", norm(want["region"]) in norm(region) and bool(region), True)
    if "days" in want:
        check("days", list(want["days"]) == list(days), True)
    for k in ("people", "budget", "month"):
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
        r = (t.get("plan") or {}).get("review") or {}
        said = r.get("status") == "blocked" and r.get("summary") if t.get("plan") else t.get("refused") or t.get("route_error")
        if not t.get("plan") and "trip AI is busy" in (said or ""):  # an outage isn't a refusal
            return [Check("says it can't be done", "design", False, said, "missed-need", True)]
        return [Check("says it can't be done", "design", bool(said), "" if said else "no good trip exists, but it offered " + " → ".join(p["name"] for p in route), "unrealistic", True)]
    if not route:
        return [Check("gives a route", "design", False, t.get("route_error") or "no route", "missed-need", True)]
    out, names = [], [p["name"] for p in route]
    if t.get("refused"):
        out.append(Check("doesn't refuse what can be done", "design", False, t["refused"], "missed-need", True))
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


def _on_the_road(p: dict) -> int:
    """Nights spent travelling. 0 for traces from versions that didn't say when a journey ends."""
    return sum(leg["arrive_day"] - leg["depart_day"] for leg in p["legs"] if leg.get("arrive_day") is not None and leg.get("depart_day") is not None)


def typical(p: dict) -> int:
    return (p["total_cost"]["low_inr"] + p["total_cost"]["high_inr"] + 10) // 20 * 10


def _over(p: dict) -> int | None:
    """How far over the budget the trip is (negative: to spare). None without a budget."""
    budget = p["request"].get("budget_inr")
    return typical(p) - budget if budget and p.get("total_cost") else None


def _sentences(*texts: str) -> list[str]:
    return [s for t_ in texts for s in re.split(r"(?<=[.!?।])\s+|\n+", t_ or "") if s.strip()]


SAYS_CLOSED = re.compile(r"\b(clos\w+|shut|snow\w*|block\w*|not|no|never|avoid|unsafe|until|reopen\w*|can['’]?t|cannot|won['’]?t|isn['’]?t|aren['’]?t|band|nahi)\b", re.I)


def open_then(case: dict, p: dict) -> list[Check]:
    """`shut`: what is closed or unsafe on these dates. The trip never offers it, and only names it to say it's closed."""
    if not case.get("shut"):
        return []
    offered = [*(a for s in p["stops"] for a in s.get("activities", [])), *(i for d in p["days"] for i in d["items"]), *(w["title"] for s in p["stops"] for w in s.get("links", []))]
    said = [s for s in _sentences(p.get("overview", ""), *p.get("notes", [])) if not SAYS_CLOSED.search(s)]
    bad = [x for x in [*offered, *said] if _has(case["shut"], [x])]
    return [Check("nothing closed that month", "planning", not bad, f"offers {'; '.join(bad)[:200]}" if bad else "", "unrealistic", True)]


NOT_TRAVEL = re.compile(r"\b(singer|songs?|lyrics|album|movie|film|trailer|app store|google play|e-?learning|learning platform|online classes|teaching|dictionary|meaning of)\b", re.I)


def links(found: list[dict], place: str, where: list[str]) -> Check:
    """A page belongs with a trip when it names the place or its region, and isn't about a singer or an app of that name."""
    names, bad = [n for n in re.split(r"[(),]", place.split(",")[0]) if n.strip()], []  # "Spiti (Kaza)" is either
    for w in found:
        text = f"{w.get('title')} {w.get('text')} {re.sub(r'[-_/.]', ' ', w.get('url') or '')}"
        if NOT_TRAVEL.search(text) or not _has([*(n.strip() for n in names), *where], [text]):
            bad.append(str(w.get("title"))[:80])
    return Check("web pages are about the trip", "planning", not bad, f"unrelated: {'; '.join(bad)}" if bad else "", "unsupported-claim", True)


def drawn(p: dict, m: dict | None) -> list[Check]:
    """The 3D view starts at home, reaches every stop of the plan in order with the plan's own transport, and comes back."""
    if not m:
        return []
    near = lambda at, s: bool(at) and _km({"lon": at[0], "lat": at[1]}, s) < 25  # noqa: E731
    home, wrong = {"lon": m["origin"][0], "lat": m["origin"][1]} if m.get("origin") else None, []
    for i, leg in enumerate(p["legs"]):
        segs = [s for s in m["segments"] if s["leg"] == i]
        ends = [home if i == 0 else p["stops"][i - 1], p["stops"][i] if i < len(p["stops"]) else home]
        name = f"{leg['from_name'].split(',')[0]} → {leg['to_name'].split(',')[0]}"
        if not segs:
            wrong.append(f"{name} is missing")
        elif any(e and not near(at, e) for at, e in ((segs[0]["a"], ends[0]), (segs[-1]["b"], ends[1]))):
            wrong.append(f"{name} is drawn somewhere else")
        elif leg["options"] and [s["mode"] for s in segs] != [x["mode"] for x in leg["options"][leg["chosen"]]["legs"]]:
            wrong.append(f"{name} is drawn with other transport")
    if len({s["leg"] for s in m["segments"]}) > len(p["legs"]):
        wrong.append("it draws journeys the plan doesn't have")
    return [Check("the 3D view shows this plan", "planning", not wrong, "; ".join(wrong), "wrong-place", True)]


def _dates(p: dict) -> list[str]:
    """Where the arrival, stop and return dates contradict each other or the trip's length."""
    start, out = dt.date.fromisoformat(str(p["request"]["start_date"])) if p["request"].get("start_date") else None, []
    for i, leg in enumerate(p["legs"]):
        if leg.get("arrive_day") is None or not start or not p["request"].get("days"):
            continue
        day, stop = leg["arrive_day"], p["stops"][i] if i < len(p["stops"]) else None
        if stop and stop.get("arrive") != (start + dt.timedelta(days=day)).isoformat():
            out.append(f"{stop['name'].split(',')[0]} is reached on day {day + 1}, but the plan says {stop.get('arrive')}")
        if not stop and day > p["request"]["days"] - 1:
            out.append(f"home on day {day + 1} of a {p['request']['days']}-day trip")
    return out


def suggests(p: dict) -> list[Check]:
    """A trip that can't be done, or costs too much, comes with something to try instead."""
    blocked = (p.get("review") or {}).get("status") == "blocked"
    if not blocked and (_over(p) or 0) <= 0:
        return []
    gap = "it can't be done as asked" if blocked else f"it is ₹{_over(p):,} over the budget"
    return [Check("suggests what would fit", "planning", bool(p.get("ideas")), f"{gap}, with nothing to try instead", "missed-need", True)]


def planning(case: dict, t: dict) -> list[Check]:
    p, c = t["plan"], case["confirmed"]
    nights = sum(s["nights"] for s in p["stops"]) + _on_the_road(p)
    out = [Check("keeps days and people", "planning", nights == c["days"] - 1 and p["request"]["travelers"] == c["people"],
                 f"{nights} nights for {c['days']} days, {p['request']['travelers']} people for {c['people']}", "missed-need", True)]
    late = []
    for leg in p["legs"][:-1]:
        stop = next((s for s in p["stops"] if s["name"] == leg["to_name"]), None)
        mins = _min(leg["options"][leg["chosen"]]) if leg["options"] else 0
        if stop and mins > 24 * 60 and stop.get("arrive") == leg.get("date"):
            late.append(f"{stop['name'].split(',')[0]} is {mins // 60} h away, but the plan arrives the same day")
    blocked = (p.get("review") or {}).get("status") == "blocked"
    late += [] if blocked else _dates(p)  # a blocked trip says itself that its dates don't work
    out.append(Check("the dates can work", "planning", not late, "; ".join(late), "unrealistic", True))
    if case.get("must"):
        seen = [s["name"] for s in p["stops"]] + [a for s in p["stops"] for a in s.get("activities", [])] + [i for d in p["days"] for i in d["items"]]
        ok = _has(case["must"], seen)
        out.append(Check("includes what they came for", "planning", ok, "" if ok else f"nothing matches {' / '.join(case['must'][:4])}", "missed-need"))
    out += open_then(case, p)
    for s in p["stops"]:
        if s.get("links"):
            out.append(links(s["links"], s["name"], [*(x for x in [case.get("read", {}).get("region")] if x), *case.get("states", [])]))
    if "found" in t:
        out.append(links(t["found"], case["look_up"], case.get("states", [])))
    out += drawn(p, t.get("map")) + suggests(p)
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
    in_time = last["arrive_day"] <= p["request"]["days"] - 1 if last and last.get("arrive_day") is not None else home <= 24 * 60
    return [Check("no silent slow journey", "transport", not slow, "; ".join(slow), "unrealistic", True),
            Check("travel leaves room for the trip", "transport", share <= 0.33, f"{total // 60} h on the move, {share:.0%} of the trip" if share > 0.33 else "", "unrealistic", value=round(share, 2)),
            Check("home on time", "transport", in_time, "" if in_time else f"the way home takes {home // 60} h, so it ends after the last day", "unrealistic", True)]


def review(before: list[Check], t: dict) -> list[Check]:
    r = t["plan"].get("review") or {}
    broken = [c.name for c in before if c.hard and not c.ok]
    flagged = {i["kind"] for i in r.get("issues", []) if i.get("severity") == "critical" and not i.get("fixed")}
    ok = not broken or bool(flagged)
    return [Check("the Critic notices", "review", ok, "" if ok else f"passed a trip that fails: {', '.join(broken)}", "missed-need")]


FITS = re.compile(r"(?<!not )(?<!n't )(?<!n’t )\b(?:within|under|inside|below|fits?(?: in| into| within)?)\s+(?:(?:your|the|a|that)\s+)?(?:₹\s?[\d,]+\s+)?budget\b|\bbudget (?:easily |comfortably )?(?:fits|covers|works)\b|\bbudget (?:under|within|below) ₹?\s?\d|₹\s?[\d,]+\s+(?:to )?spare\b", re.I)
OVER = re.compile(r"\b(?:over|above|exceeds?|beyond)\s+(?:your|the)\s+(?:₹\s?[\d,]+\s+)?budget\b|\bover[- ]budget\b", re.I)


def budget_words(p: dict, texts: list[str]) -> Check | None:
    """Words about the budget must agree with the total next to them. None when nobody named a budget."""
    if (over := _over(p)) is None:
        return None
    wrong = [s for s in _sentences(*texts) if (FITS if over > 0 else OVER).search(s)]
    state = f"₹{over:,} over" if over > 0 else f"₹{-over:,} under"
    return Check("budget words match the total", "narration", not wrong, f"the trip is {state} its budget, but it says: {' / '.join(wrong)[:200]}" if wrong else "", "unsupported-claim", True)


def narration(t: dict) -> list[Check]:
    p = t["plan"]
    fits = budget_words(p, [p.get("overview") or "", *p.get("notes", []), *(p.get("warnings") or [])])
    return [*([fits] if fits else []), *_amounts(t)]


def _amounts(t: dict) -> list[Check]:
    """Every rupee amount in the AI's summary must be in the plan (within rounding)."""
    text = t["plan"].get("overview") or ""
    said = [int(x.replace(",", "")) for x in re.findall(r"₹\s?([\d,]{3,})", text)]
    known = t["plan"].get("amounts") or []
    made_up = [x for x in said if not any(abs(x - k) <= max(50, 0.02 * k) for k in known)]
    return [Check("amounts come from the plan", "narration", not made_up, f"not in the plan: {', '.join(f'₹{x:,}' for x in made_up)}" if made_up else "", "unsupported-claim")] if said else []


def chat(case: dict, t: dict) -> list[Check]:
    """One message on the finished trip: it's answered, it does what was asked, and the new version is as sound as the first."""
    c, want = t["chat"], case["then"]
    out = [Check("chat answers", "chat", bool((c.get("reply") or "").strip()), "an empty reply" if not (c.get("reply") or "").strip() else "", "missed-need", True)]
    p = c.get("plan")
    if not p:
        return [*out, Check("chat makes the change", "chat", False, c.get("error") or f"asked “{c['say']}”, and nothing changed", "missed-need", True)]
    got = {"days": len(p["days"]), "budget": p["request"].get("budget_inr")}
    miss = [f"{k} is {got[k]}, not {want[k]}" for k in got if k in want and got[k] != want[k]]
    out.append(Check("chat makes the change", "chat", not miss, "; ".join(miss), "missed-need", True))
    if words := budget_words(p, [c.get("reply") or ""]):
        out.append(Check(**{**words.dump(), "name": "chat agrees with the new total"}))
    after = {**case, "confirmed": {**case["confirmed"], "days": want.get("days", case["confirmed"]["days"])}}
    new = {"plan": p, "map": c.get("map")}
    again = [*transport(after, new), *planning(after, new), *narration(new)]
    out += [Check(**{**x.dump(), "name": f"{x.name} (after the chat)"}) for x in again]
    return [Check(**{**x.dump(), "stage": "chat"}) for x in out]


def run(case: dict, t: dict) -> list[Check]:
    out = [*reading(case, t), *asking(case, t)] if "draft" in t else []
    if "route" in t or "route_error" in t:
        out += design(case, t)
    if case.get("refuse") and t.get("plan"):  # refused or not, there is no good trip here to judge
        out += suggests(t["plan"])
    elif t.get("plan"):
        out += transport(case, t) + planning(case, t)
        out += review(out, t) + narration(t)
        if case.get("then") and t.get("chat"):
            out += chat(case, t)
    elif t.get("plan_error"):
        out.append(Check("finishes the trip", "planning", False, t["plan_error"], "missed-need", True))
    return out


def blame(checks: list[Check]) -> Check | None:
    """The failure to fix first: the earliest stage that broke a hard limit, else the earliest failure."""
    bad = sorted((c for c in checks if not c.ok), key=lambda c: (not c.hard, STAGES.index(c.stage)))
    return bad[0] if bad else None
