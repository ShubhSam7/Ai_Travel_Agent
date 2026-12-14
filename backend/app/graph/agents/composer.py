"""Composer: turns research results into a TripPlan (deterministic: budget, stay choice, day-by-day)."""

from __future__ import annotations

import copy
import datetime as dt
from typing import Any

from backend.app import planner
from backend.app.models import CostBand, DayOverride, StopPlan, TravelLeg, TripPlan
from mcp_servers.common.knowledge import load_yaml
from mcp_servers.stays import logic as stays

from .research import chain, steps_for


def compose_plan(state: dict) -> tuple[TripPlan, dict[str, Any]]:
    req, stop_ps, nights = state["request"], state["stop_ps"], state["nights"]
    results = state.get("results") or {}
    by_key = {s.key: results.get(s.cache) for s in steps_for(state)}
    # Results may be shared with the parent plan: never mutate them.
    get = lambda k: copy.deepcopy(by_key.get(k))  # noqa: E731

    stop_plans: list[StopPlan] = []
    for i, p in enumerate(stop_ps):
        season = get(f"season{i}")
        st_list = get(f"stays{i}") or []
        if season and season.score >= 9:  # peak season → stays cost more
            m = load_yaml("fares.yaml")["stay_per_night"]["peak_multiplier"]
            for s in st_list:
                if s.price_per_night:
                    s.price_per_night = CostBand(low_inr=round(s.price_per_night.low_inr * m, -1),
                                                 high_inr=round(s.price_per_night.high_inr * m, -1))
        social = get(f"social{i}") or {}
        guide = get(f"guide{i}")
        arrive_idx = sum(nights[:i])
        links = {}
        if req.start_date and nights[i]:
            ci = req.start_date + dt.timedelta(days=arrive_idx)
            links = stays.booking_links(p.name, ci, ci + dt.timedelta(days=nights[i]), min(req.travelers, 16))
        stop_plans.append(StopPlan(
            name=p.label, lat=p.lat, lon=p.lon, nights=nights[i], season=season,
            activities=get(f"acts{i}") or [], stays=st_list,
            insights=planner.guide_tips(guide) + [x for k in ("reddit", "instagram", "x") for x in social.get(k, [])],
            web_finds=get(f"web{i}") or [], metro=get(f"metro{i}"),
            guide_url=guide["url"] if guide else None, booking_links=links,
        ))
    ch = chain(state)
    legs = [TravelLeg(from_name=ch[i][1].label, to_name=ch[i + 1][1].label,
                      date=(req.start_date + dt.timedelta(days=sum(nights[:i]))) if req.start_date else None,
                      options=get(f"leg{i}") or []) for i in range(len(ch) - 1)]
    plan = planner.compose(req, stop_plans, legs, get("groups") or [], get("metro_origin"))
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


def apply_day_overrides(plan: TripPlan, overrides: list[DayOverride]) -> None:
    for o in overrides:
        for d in plan.days:
            if d.day == o.day:
                if o.title:
                    d.title = o.title
                if o.items:
                    d.items = o.items
