"""Reality Critic: audits the composed plan the way a seasoned traveller would, and attaches a concrete fix to each
problem it can solve. Deterministic, so it's fast, testable and never invents a problem.

  budget    typical total above the budget (fix: cheapest option on every leg)
  fatigue   10h+ on the move and still an evening out, or a full day straight after (fix: rest after long journeys)
  season    a stop rated "Avoid" this month (warning only: changing the destination is the traveller's call)
  geo       a stop that landed away from the rest of the trip, like a same-named village in another state (fix: find it
            again in the trip's own state); else the stop order backtracks (fix: reorder with planner.best_order);
            two stops 700+ km apart on purpose are only a warning
  stay      the picked stay isn't a real stay (fix: swap it for the next one)

The graph allows one revision: issues found → revise → compose again → critic again → approve."""

from __future__ import annotations

from typing import Any

from backend.app import places, planner
from backend.app.models import PlanReview, ReviewIssue, TripPlan
from mcp_servers.common.geocode import haversine_km

from .common import short
from .stays import is_junk

LONG_TRANSIT_MIN = 10 * 60
HAUL_MIN = 14 * 60
FAR_KM = 700


def _issue(kind: str, severity: str, message: str, target: str, fix: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"kind": kind, "severity": severity, "message": message, "target": target, "fix": fix}


def travel_days(plan: TripPlan) -> list[tuple[int, int]]:
    """(day index, leg index) of each "Travel to …" day; the composer gives stop i the leg i."""
    out, leg = [], 0
    for di, d in enumerate(plan.days):
        if d.title.startswith("Travel to "):
            out.append((di, leg))
            leg += 1
    return out


def _route_km(origin, stops) -> float:
    pts = [origin, *stops, origin]
    return sum(haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(pts, pts[1:]))


def better_order(origin_p: Any, stop_ps: list[Any]) -> tuple[list[int], int] | None:
    """(visiting order, km saved) when the stops clearly backtrack, else None."""
    if not origin_p or len(stop_ps) < 2:
        return None
    order = planner.best_order(origin_p, stop_ps)
    now, best = _route_km(origin_p, stop_ps), _route_km(origin_p, [stop_ps[i] for i in order])
    if order == list(range(len(stop_ps))) or now <= best * 1.2 or now - best <= 80:
        return None
    return order, round(now - best)


def review(plan: TripPlan, state: dict[str, Any]) -> list[dict[str, Any]]:
    req, adj = plan.request, state.get("adjustments") or {}
    issues: list[dict[str, Any]] = []

    # budget
    if req.budget_inr and plan.total_cost and plan.total_cost.mid > req.budget_inr:
        over = plan.total_cost.mid - req.budget_inr
        forced = {x["key"] for x in (state.get("transit_report") or {}).get("legs", []) if x.get("forced")}
        # A route the traveller asked for is theirs to change, not a saving for the critic to make.
        dearer = [lg for lg in plan.legs if lg.options and lg.chosen != 0 and f"{lg.from_name}→{lg.to_name}" not in forced]
        severe = plan.total_cost.mid > req.budget_inr * 1.1
        issues.append(_issue(
            "budget", "critical" if severe and dearer else "warning",
            f"Typical cost ₹{plan.total_cost.mid:,} is ₹{over:,} over the ₹{req.budget_inr:,} budget"
            + ("; cheaper routes are available" if dearer else ""),
            "total", {"action": "cheapest_legs"} if dearer and not adj.get("cheapest_legs") else None))

    # fatigue
    for di, li in travel_days(plan):
        leg = plan.legs[li] if li < len(plan.legs) else None
        minutes = planner.total_minutes(leg.pick) if leg and leg.pick else 0
        if minutes < LONG_TRANSIT_MIN:
            continue
        day = plan.days[di]
        nxt = plan.days[di + 1] if di + 1 < len(plan.days) else None
        evening = any(i.startswith("Evening:") and "rest after" not in i for i in day.items)
        packed_next = bool(nxt and not nxt.title.startswith(("Travel to ", "Head home")) and len(nxt.items) >= 3
                           and not nxt.items[0].startswith("Easy start"))
        if evening or packed_next:
            issues.append(_issue("fatigue", "critical",
                                 f"Day {day.day}: about {minutes // 60}h on the move, then "
                                 + ("an evening out" if evening else f"a full day of sights on Day {nxt.day}"),
                                 f"day{day.day}", {"action": "rest_after_long_transit"}))
        elif minutes >= HAUL_MIN:
            issues.append(_issue("fatigue", "warning", f"Day {day.day}: a {minutes // 60}h journey — "
                                 "consider the faster option or breaking it up", f"haul{day.day}"))
    home = plan.legs[-1].pick if plan.legs else None
    if home and planner.total_minutes(home) >= HAUL_MIN:
        issues.append(_issue("fatigue", "warning", f"The trip home takes about {planner.total_minutes(home) // 60}h",
                             "home"))

    # season
    for st in plan.stops:
        if st.season and st.season.label == "Avoid":
            issues.append(_issue("season", "warning", f"{short(st.name)} is rated Avoid this month ({st.season.score}/10)"
                                 + (f": {st.season.reasons[0]}" if st.season.reasons else ""), short(st.name)))

    # geography
    origin_p, stop_ps = state.get("origin_p"), state.get("stop_ps") or []
    typed = [s.place for s in state.get("stop_reqs") or []]
    lost = places.misplaced(typed, stop_ps) if len(typed) == len(stop_ps) else []
    for i, far, st_name in lost:
        p = stop_ps[i]
        issues.append(_issue("geo", "critical",
                             f"{p.title} was placed in {p.state or p.country_code or 'the wrong region'}, ~{round(far):,} km "
                             f"from the other stops" + (f" in {st_name}" if st_name else ""), f"place:{i}",
                             {"action": "reresolve", "index": i, "name": typed[i]}))
    if origin_p and len(stop_ps) >= 2 and not lost:  # an order worked out from a wrong place means nothing
        if found := better_order(origin_p, stop_ps):
            order, saved = found
            issues.append(_issue("geo", "critical",
                                 f"The stop order backtracks: ~{saved:,} km more than "
                                 + " → ".join(stop_ps[i].title for i in order), "order",
                                 {"action": "reorder", "order": order}))
        for a, b in zip(stop_ps, stop_ps[1:]):
            km = haversine_km(a.lat, a.lon, b.lat, b.lon)
            if km > FAR_KM:
                issues.append(_issue("geo", "warning", f"{a.name} and {b.name} are ~{round(km):,} km apart",
                                     f"{a.name}-{b.name}"))

    # stays
    for st in plan.stops:
        if st.stay_pick and is_junk(st.stay_pick):
            issues.append(_issue("stay", "critical", f"{st.stay_pick} near {short(st.name)} isn't a bookable stay",
                                 st.stay_pick, {"action": "avoid_stay", "name": st.stay_pick}))
    return issues


def needs_revision(issues: list[dict[str, Any]]) -> bool:
    return any(i["severity"] == "critical" and i.get("fix") for i in issues)


def verdict(first: list[dict[str, Any]], now: list[dict[str, Any]], revised: bool) -> PlanReview:
    """The review shown on the plan: what the critic found, and which of it the revision fixed."""
    key = lambda i: (i["kind"], i["target"])  # noqa: E731
    still = {key(i) for i in now}
    issues = [ReviewIssue(kind=i["kind"], severity=i["severity"], message=i["message"], fixed=revised and key(i) not in still)
              for i in first]
    seen = {key(i) for i in first}
    issues += [ReviewIssue(kind=i["kind"], severity=i["severity"], message=i["message"]) for i in now if key(i) not in seen]
    fixed = sum(i.fixed for i in issues)
    open_ = [i for i in issues if not i.fixed]
    if fixed:
        summary = f"Fixed {fixed} issue{'s' * (fixed > 1)}" + (f"; {len(open_)} to keep in mind" if open_ else "")
    elif open_:
        summary = f"{len(open_)} thing{'s' * (len(open_) > 1)} to keep in mind"
    else:
        summary = "Budget, pace, season, route and stays all check out"
    return PlanReview(status="revised" if revised else "approved", issues=issues, summary=summary)
