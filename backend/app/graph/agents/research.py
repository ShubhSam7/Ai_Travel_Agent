"""Research steps: the tool calls behind a plan (routes, season, places, stays, guides, metro, social, group trips).

Each step has a *cache key* built from everything its result depends on (place, month, interests…). A refined plan
reuses every result whose key is unchanged and only re-runs the rest, so "make it cheaper" re-runs nothing and
"add Hampi" only runs Hampi's steps and the legs that touch it.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import TypeAdapter

from backend.app import planner, safety
from backend.app.config import get_settings
from backend.app.models import (
    Activity, GroupTrip, Insight, MetroInfo, RouteOption, SeasonVerdict, Stay, WebFind,
)
from mcp_servers.common.geocode import Place, geocode
from mcp_servers.geo import logic as geo
from mcp_servers.research import logic as research
from mcp_servers.stays import logic as stays
from mcp_servers.weather import logic as weather

HILLS = ("Himachal", "Uttarakhand", "Ladakh", "Sikkim", "Kashmir", "Meghalaya")


@dataclass
class Step:
    key: str                                  # progress-event key shown in the UI (leg0, acts1 …)
    cache: str                                # result key: kind|inputs…
    label: str
    make: Callable[[], Awaitable[Any]]
    summarize: Callable[[Any], str]


def _norm(s: str) -> str:
    return s.strip().lower()


def fmt_routes(opts: list[RouteOption] | None) -> str:
    if not opts:
        return "No route found"
    return " · ".join(f"{o.label}: {'+'.join(l.mode.value for l in o.legs)}" for o in opts)


def chain(state: dict) -> list[tuple[str, Place]]:
    req, origin_p = state["request"], state["origin_p"]
    typed = lambda name, p: p.query if p.region else name  # timetables know Ratnagiri, not "Konkan (Ratnagiri)"
    home = (typed(req.origin, origin_p), origin_p)
    return [home, *[(typed(s.place, p), p) for s, p in zip(state["stop_reqs"], state["stop_ps"])], home]


def by_key(state: dict) -> dict[str, Any]:
    """This trip's research results by step key (leg0, stays1 …). Shared with the parent plan: don't mutate."""
    results = state.get("results") or {}
    return {s.key: results.get(s.cache) for s in steps_for(state)}


async def leg_task(an: str, ap: Place, bn: str, bp: Place, travelers: int, on: dt.date | None, asked: Any,
                   month: int | None = None) -> list[RouteOption]:
    """The usual options, plus the exact journey the traveller asked for ("via Delhi") when they asked for one."""
    opts = await planner.transport_options(an, ap, bn, bp, travelers, on=on, month=month)
    if asked is None:
        return opts
    try:
        own = await planner.via_route(an, ap, asked.via, await geocode(asked.via), bn, bp, asked.mode, asked.then, travelers, on, month)
    except Exception:  # noqa: BLE001 — an unknown town or no route: the transit agent reports it as unmet
        own = None
    return [*opts, own] if own else opts


def leg_date(state: dict, i: int) -> dt.date | None:
    """The day leg `i` is searched for: the day the composed plan leaves on once that is known (a long journey pushes
    everything after it), until then the day it would leave if travel took no time."""
    known = state.get("leg_dates") or []
    if len(known) == len(state["nights"]) + 1:
        return known[i]
    start = state["request"].start_date
    return start + dt.timedelta(days=sum(state["nights"][:i])) if start else None


async def closed_roads(state: dict) -> dict[int, str]:
    """For legs with no way to travel: the pass, shut on those dates, that the road needs. The road lookup is cached."""
    found, ch, out = by_key(state), chain(state), {}
    for i, ((_, a), (_, b)) in enumerate(zip(ch, ch[1:])):
        month = on.month if (on := leg_date(state, i)) else state["month"]
        if not found.get(f"leg{i}") and safety.shut_passes(a, b, month):
            if shut := (await geo.road_route(a, b, month=month))["closed"]:
                out[i] = shut
    return out


def steps_for(state: dict) -> list[Step]:
    """Every research step for this trip, in the order the UI lists them."""
    req = state["request"]
    month, stop_reqs, stop_ps, nights, origin_p = state["month"], state["stop_reqs"], state["stop_ps"], state["nights"], state["origin_p"]
    interests = ",".join(sorted(_norm(i) for i in req.interests))
    multi = len(stop_ps) > 1
    out: list[Step] = []
    ch = chain(state)

    for i in range(len(ch) - 1):
        (an, ap), (bn, bp) = ch[i], ch[i + 1]
        label = f"Routes {ap.name} → {bp.name}" if multi else ("Finding routes there" if i == 0 else "Finding routes back")
        on = leg_date(state, i)  # trains that don't leave that day are left out
        asked = next((p for p in reversed(req.route_prefs) if p.via and p.leg == ("outbound" if i == 0 else "return" if i == len(ch) - 2 else "")), None)
        key = f"|via:{_norm(asked.via)}:{asked.mode and asked.mode.value}:{asked.then and asked.then.value}" if asked else ""
        out.append(Step(f"leg{i}", f"leg|{_norm(an)}|{_norm(bn)}|{req.travelers}|{on or month}|dated{key}", label,
                        lambda an=an, ap=ap, bn=bn, bp=bp, on=on, asked=asked: leg_task(an, ap, bn, bp, req.travelers, on, asked, month),
                        fmt_routes))

    async def season_task(p: Place) -> SeasonVerdict:
        try:
            normals = await weather.month_normals(p, month)
        except Exception:
            normals = None
        return weather.score_season(p, month, normals, req.interests)

    async def acts_task(p: Place) -> list[Activity]:
        radius = 35 if any(h in (p.state or "") for h in HILLS) else 20
        acts = await geo.nearby_attractions(p, radius, req.interests, limit=40, per_interest=10)
        await geo.add_altitudes(acts)
        safety.mark(acts, p.state, month)
        return acts

    async def guide_task(p: Place) -> dict[str, Any]:
        try:
            return await geo.destination_guide(p.name)
        except ValueError:  # no article for the base town: the region often has one (Wayanad, Coorg)
            if not p.region:
                raise
            return await geo.destination_guide(p.region)

    settings = get_settings()
    for i, p in enumerate(stop_ps):
        sfx = f" · {p.name}" if multi else ""
        pk = _norm(p.label)
        out += [
            Step(f"season{i}", f"season|{pk}|{month}|{interests}", "Season & weather" + sfx, lambda p=p: season_task(p),
                 lambda v: f"{v.label} ({v.score}/10)" + (f" — {v.reasons[0]}" if v.reasons else "")),
            Step(f"acts{i}", f"acts|{pk}|{month}|{interests}|months", "Places & activities" + sfx, lambda p=p: acts_task(p),
                 lambda a: f"{sum(x.season_ok for x in a)} places" + "".join(
                     f"{', ' if i else ': '}{n} {c}" for i, (c, n) in enumerate(Counter(x.category for x in a if x.season_ok).most_common()))),
            Step(f"web{i}", f"web|{pk}|{interests}|regional", "Web search per interest" + sfx,
                 lambda p=p: research.activity_web(p.query, req.interests or ["sightseeing"]), lambda w: f"{len(w)} guides & operators"),
            Step(f"stays{i}", f"stays|{pk}", "Places to stay" + sfx, lambda p=p: stays.find_stays(p, 5, None, False, 12),
                 lambda s: f"{len(s)} stays: " + ", ".join(sorted({x.kind.value.replace('_', ' ') for x in s}))),
            Step(f"guide{i}", f"guide|{pk}", "Travel guide" + sfx, lambda p=p: guide_task(p),
                 lambda g: f"Wikivoyage: {g['title']}"),
            Step(f"metro{i}", f"metro|{pk}", "Metro check" + sfx, lambda p=p: geo.metro_info(p), planner._metro_msg),
        ]
        if i < settings.social_max_stops:
            out.append(Step(f"social{i}", f"social|{pk}", "Reddit, Instagram & X" + sfx, lambda p=p: research.social_insights(p.query),
                            lambda r: " · ".join(f"{len(v)} {k}" for k, v in r.items())))
    out.append(Step("metro_origin", f"metro|{_norm(origin_p.label)}", f"Metro check · {origin_p.name}",
                    lambda: geo.metro_info(origin_p), planner._metro_msg))

    budget_pp = req.budget_inr // req.travelers if req.budget_inr else None
    # Use the user's own words ("Goa", not the geocoded "Panjim"): that's what operators name their trips.
    by_nights = sorted(range(len(stop_reqs)), key=lambda i: -nights[i])[:2]
    names = [stop_ps[i].region or stop_reqs[i].place.split(",")[0].strip() for i in by_nights]
    out.append(Step("groups", f"groups|{_norm(','.join(names))}|{_norm(origin_p.name)}|{month}|{budget_pp}", "Group trips you can join",
                    lambda: planner._group_trips(names, origin_p.name, month, budget_pp),
                    lambda g: f"{len(g)} group trips" + (f", {sum(1 for t in g if t.fits_budget)} within budget" if budget_pp else "")))
    return out


# ---------------------------------------------------------------- (de)serialising results for refine

_ADAPTERS: dict[str, TypeAdapter] = {
    "leg": TypeAdapter(list[RouteOption]),
    "season": TypeAdapter(SeasonVerdict),
    "acts": TypeAdapter(list[Activity]),
    "web": TypeAdapter(list[WebFind]),
    "stays": TypeAdapter(list[Stay]),
    "guide": TypeAdapter(dict[str, Any]),
    "metro": TypeAdapter(MetroInfo),
    "social": TypeAdapter(dict[str, list[Insight]]),
    "groups": TypeAdapter(list[GroupTrip]),
}


def dump_results(results: dict[str, Any]) -> str:
    out = {}
    for k, v in results.items():
        ad = _ADAPTERS.get(k.split("|", 1)[0])
        if ad is not None and v is not None:
            out[k] = ad.dump_python(v, mode="json")
    return json.dumps(out, default=str)


def load_results(raw: str | dict | None) -> dict[str, Any]:
    if not raw:
        return {}
    data = json.loads(raw) if isinstance(raw, str) else raw
    out = {}
    for k, v in data.items():
        ad = _ADAPTERS.get(k.split("|", 1)[0])
        if ad is None:
            continue
        try:
            out[k] = ad.validate_python(v)
        except Exception:
            continue  # a schema change made it unreadable: the step simply re-runs
    return out
