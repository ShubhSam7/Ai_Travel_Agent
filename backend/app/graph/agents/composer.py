"""Composer ("synthesize"): turns research results and the subagents' reports into a TripPlan (deterministic: budget,
stay choice, day-by-day), then applies the Reality Critic's adjustments on the revision pass."""

from __future__ import annotations

import copy
import datetime as dt
from typing import Any

from backend.app import planner, safety
from backend.app.models import Activity, CostBand, DayOverride, StopPlan, TravelLeg, TripPlan
from mcp_servers.common.knowledge import load_yaml
from mcp_servers.stays import logic as stays

from .critic import asked_for
from .research import chain, steps_for
from .stays import curate


def compose_plan(state: dict, closed: dict[int, str] | None = None) -> tuple[TripPlan, dict[str, Any]]:
    req, stop_ps, nights = state["request"], state["stop_ps"], state["nights"]
    results = state.get("results") or {}
    by_key = {s.key: results.get(s.cache) for s in steps_for(state)}
    # Results may be shared with the parent plan: never mutate them.
    get = lambda k: copy.deepcopy(by_key.get(k))  # noqa: E731

    adj = state.get("adjustments") or {}
    stays_rep = (state.get("stays_report") or {}).get("stops", {})
    rank = (state.get("scout_report") or {}).get("rank", {})
    stop_plans: list[StopPlan] = []
    for i, p in enumerate(stop_ps):
        season = get(f"season{i}")
        st_list = curate(get(f"stays{i}") or [], (stays_rep.get(p.label) or {}).get("picks", []), adj.get("avoid_stays"))
        if season and season.score >= 9:  # peak season → stays cost more
            m = load_yaml("fares.yaml")["stay_per_night"]["peak_multiplier"]
            for s in st_list:
                if s.price_per_night:
                    s.price_per_night = CostBand(low_inr=round(s.price_per_night.low_inr * m, -1),
                                                 high_inr=round(s.price_per_night.high_inr * m, -1))
        social = get(f"social{i}") or {}
        guide = get(f"guide{i}")
        stop_plans.append(StopPlan(
            name=p.label, lat=p.lat, lon=p.lon, nights=nights[i], season=season,
            activities=ranked(get(f"acts{i}") or [], rank.get(p.label, [])), stays=st_list,
            insights=planner.guide_tips(guide) + [x for k in ("reddit", "instagram", "x") for x in social.get(k, [])],
            web_finds=[w for w in get(f"web{i}") or [] if safety.link_in_season(w.interest, w.title, p.state, state["month"])], metro=get(f"metro{i}"),
            guide_url=guide["url"] if guide else None,
        ))
    ch = chain(state)
    legs = [TravelLeg(from_name=ch[i][1].label, to_name=ch[i + 1][1].label,  # planner.compose sets the date
                      options=get(f"leg{i}") or []) for i in range(len(ch) - 1)]
    for i, name in (closed or {}).items():
        legs[i].closed_pass = name
    apply_transit(legs, state.get("transit_report") or {}, cheapest=bool(adj.get("cheapest_legs")))
    if adj.get("fit_dates") or adj.get("cheapest_legs"):  # the cheapest route is no saving when it misses the last day
        fit_dates(legs, state)
    groups = [g for g in get("groups") or [] if all(safety.link_in_season("", g.title, p.state, state["month"]) for p in stop_ps)]
    plan = planner.compose(req, stop_plans, legs, groups, get("metro_origin"))
    for st, p in zip(plan.stops, stop_ps):  # booking dates follow the real arrival, not the planned one
        if st.arrive and st.nights:
            st.booking_links = stays.booking_links(p.name, st.arrive, st.arrive + dt.timedelta(days=st.nights),
                                                   min(req.travelers, 16))
    for x in (state.get("transit_report") or {}).get("legs", []):
        if x.get("unmet"):
            plan.warnings.append(f"You asked for a {x['unmet']} from {x['from']} to {x['to']}, but none was found; "
                                 "the plan uses the best alternative.")
    for w in (state.get("scout_report") or {}).get("warnings", []):
        if w not in plan.warnings:
            plan.warnings.append(w)
    if adj.get("rest_after_long_transit"):
        rest_after_long_transit(plan)
    apply_day_overrides(plan, state.get("day_overrides") or [])
    plan.parent = state.get("parent")

    origin_p = state["origin_p"]
    extras: dict[str, Any] = {"origin": {"name": origin_p.label, "lat": origin_p.lat, "lon": origin_p.lon},
                              "dest": {"name": stop_ps[0].label, "lat": stop_ps[0].lat, "lon": stop_ps[0].lon},
                              "credits_remaining": planner.research._credits["remaining"]}
    if stop_plans and stop_plans[0].booking_links:
        extras["booking_links"] = stop_plans[0].booking_links
    if g := by_key.get("guide0"):
        extras["guide"] = g
    if state.get("suggestion"):
        extras["suggestion"] = state["suggestion"]
    return plan, extras


def ranked(acts: list[Activity], order: list[str]) -> list[Activity]:
    """The Scout's best-for-the-vibe activities first (they seed the day plans), the rest as found."""
    pos = {n.lower(): k for k, n in enumerate(order)}
    return sorted(acts, key=lambda a: pos.get(a.name.lower(), len(pos)))


def apply_transit(legs: list[TravelLeg], report: dict[str, Any], cheapest: bool = False) -> None:
    """The Transit agent's pick and trade-off notes per leg (matched by from→to); cheapest when the critic says so."""
    by_key = {x["key"]: x for x in report.get("legs", [])}
    for leg in legs:
        r = by_key.get(f"{leg.from_name}→{leg.to_name}")
        if not r or not leg.options:
            continue
        if len(r["options"]) == len(leg.options):
            for opt, note in zip(leg.options, r.get("notes") or []):
                if not opt.via:  # a gateway route explains itself from the real timetable
                    opt.note = note or None
            leg.chosen = 0 if cheapest and not r.get("forced") else r.get("choose", 0)


def fit_dates(legs: list[TravelLeg], state: dict) -> None:
    """Swap the picks for the cheapest routes that get the traveller home by the last day, or for the quickest when none
    do. Picks that fit already stay, and so does a route the traveller asked for."""
    req, nights = state["request"], state["nights"]
    last = planner.last_day(req, nights)
    if last is None or planner.ways(legs, nights, req.travelers, set(range(len(legs))))[0].days <= last + 1:
        return
    found = planner.ways(legs, nights, req.travelers, asked_for(legs, state))
    best = next((w for w in reversed(found) if w.days <= last + 1), found[0])
    for leg, k in zip(legs, best.picks):
        leg.chosen = k


def rest_after_long_transit(plan: TripPlan) -> None:
    """After 10h+ on the move: no evening plans that day, and an easy start (two sights at most) the next."""
    from .critic import LONG_TRANSIT_MIN, travel_days

    for di, li in travel_days(plan):
        leg = plan.legs[li] if li < len(plan.legs) else None
        if not leg or not leg.pick or planner.total_minutes(leg.pick) < LONG_TRANSIT_MIN:
            continue
        day = plan.days[di]
        if any(i.startswith("Evening:") for i in day.items):
            day.items = [i for i in day.items if not i.startswith("Evening:")] + ["Evening: rest after the long journey"]
        nxt = next((d for d in plan.days[di + 1:] if not d.title.startswith("On the way")), None)
        if nxt and not nxt.title.startswith(("Travel to ", "Head home", "Arrive ")) and len(nxt.items) > 2:
            arrival = [i for i in nxt.items if i.startswith(("Arrive in ", "Check in:"))]
            sights = [i for i in nxt.items if i not in arrival]
            nxt.items = [*arrival, "Easy start: take it slow after the journey", *sights[:2]]


def apply_day_overrides(plan: TripPlan, overrides: list[DayOverride]) -> None:
    unsafe = [n.lower() for s in plan.stops for n in s.left_out]
    for o in overrides:
        for d in plan.days:
            if d.day == o.day:
                safe = lambda text: not any(n in text.lower() for n in unsafe)  # noqa: E731
                if o.title and safe(o.title):
                    d.title = o.title
                if items := [i for i in o.items or [] if safe(i)]:
                    d.items = items
