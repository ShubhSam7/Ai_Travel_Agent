"""Reality Critic: audits the composed plan the way a seasoned traveller would, and attaches a concrete fix to each
problem it can solve. Deterministic, so it's fast, testable and never invents a problem.

  budget    typical total above the budget (fix: cheapest option on every leg)
  fatigue   10h+ on the move and still an evening out, or a full day straight after (fix: rest after long journeys)
  season    a stop rated "Avoid" this month (warning only: changing the destination is the traveller's call)
  geo       a stop that landed away from the rest of the trip, like a same-named village in another state (fix: find it
            again in the trip's own state); else the stop order backtracks (fix: reorder with planner.best_order);
            two stops 700+ km apart on purpose are only a warning
  stay      the picked stay isn't a real stay (fix: swap it for the next one)
  dates     the journeys, with time to change and some waking hours at every stop, don't get the traveller home by the
            last day (fix: the cheapest routes that do; when even the quickest don't, the plan is blocked). A trip
            they asked to make by road, that can't be driven in those days or that month, is blocked too (roads.py)

Last, `guard` blocks what must never reach the traveller: a sight or check-in before they can be there, a closed or
unsafe place, a claim that an over-budget trip fits, an arrival time or free day the plan doesn't have, or a journey
that leaves before the previous one lands. The summary's words follow the season too (season_text.py): no hike or
unlisted village in a mountain winter, and no sleeper bus where the plan has an ordinary one.

The graph allows one revision: issues found → revise → compose again → critic again → approve."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from backend.app import money, places, planner, rides, season_text, timing
from backend.app.models import PlanReview, ReviewIssue, TripPlan
from mcp_servers.common.geocode import haversine_km

from .common import short
from .stays import is_junk

LONG_TRANSIT_MIN = 10 * 60
HAUL_MIN = 14 * 60
FAR_KM = 700


def _names(text: str, names: list[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I) for n in names)


def guard(plan: TripPlan) -> list[dict[str, Any]]:
    """Take impossible, unsafe and false lines out of the day plan and summary. What can't be taken out (travel times
    that overlap) comes back with no fix, and the plan is marked blocked."""
    issues: list[dict[str, Any]] = []
    closed = [n for s in plan.stops for n in s.left_out]
    over = bool(plan.over_budget_inr)
    out_of_season = season_text.checker(plan)
    travel = {line for lg in plan.legs if lg.pick for label in ("Travel home", *(f"Travel to {short(s.name)}" for s in plan.stops))
              for line in planner._leg_text(lg.pick, label)}

    early: list[list[str]] = [[] for _ in plan.days]  # per day, sights of a stop not reached yet
    for st, leg in zip(plan.stops, plan.legs):
        if leg.arrive_day is None:
            continue
        hour, minute = map(int, leg.arrive_time.split(":"))
        too_late = hour * 60 + minute >= planner.EVENING_CUTOFF
        for i in range(min(len(plan.days), leg.arrive_day + too_late)):
            early[i] += [a.name for a in st.activities if a.name.lower() != short(st.name).lower()]

    def bad(text: str, day: int) -> str | None:
        if _names(text, closed):
            return "closed"
        if text in travel or text.startswith("Check out"):
            return None
        if timing.too_early(plan, day, text):
            return "time"
        if text.startswith(("Arrive in ", "Check in:")):
            return None
        if _names(text, early[day]):
            return "time"
        if out_of_season(text, day):
            return "closed"
        return "budget" if over and money.says_it_fits(text, plan.request.budget_inr) else None

    said = {"closed": "a closed or unsafe place", "time": "something before you can be there", "budget": "a false budget claim"}
    for i, d in enumerate(plan.days):
        found = {why for line in d.items if (why := bad(line, i))}
        d.items = [line for line in d.items if not bad(line, i)]
        if not d.title.startswith("Travel to ") and (why := bad(d.title, i)):
            found.add(why)
            d.title = f"Day {d.day}"
        for why in sorted(found):
            issues.append(_issue(why, "warning", f"Day {d.day}: removed {said[why]}", f"{why}{d.day}", {"action": "removed"}))

    if notes := plan.ai:
        ok = lambda text: not _names(text, closed) and not (over and money.says_it_fits(text, plan.request.budget_inr))  # noqa: E731
        safe = lambda text, day=None: not out_of_season(text, day)  # noqa: E731
        right = lambda text: not timing.says_wrong_time(plan, text)  # noqa: E731
        kept = money.keep_sentences(notes.overview, right)
        if kept != notes.overview.strip():  # say it right instead
            kept = f"{kept} {timing.line(plan)}".strip()
        notes.overview = money.keep_sentences(kept, lambda s: s.startswith("Budget check:") or (ok(s) and safe(s)))
        notes.overview = rides.name_bus_right(notes.overview, rides.picked(plan))
        notes.watch_outs = [x for x in notes.watch_outs if ok(x) and right(x) and safe(x)]
        notes.savings = [x for x in notes.savings if ok(x) and safe(x)]
        for n in notes.day_notes:
            n.note = money.keep_sentences(n.note, lambda s, n=n: right(s) and safe(s, n.day - 1) and not timing.too_early(plan, n.day - 1, s))
            n.note = rides.name_bus_right(n.note, rides.picked(plan, n.day - 1))
        notes.day_notes = [n for n in notes.day_notes if n.note and ok(n.note)]
        notes.top_tips = [t for t in notes.top_tips if ok(t.text) and safe(t.text)]

    for lg in plan.legs:
        for o in lg.options:
            o.note = rides.name_bus_right(o.note, o.legs) if o.note else o.note
        if lg.closed_pass and not lg.options:
            issues.append(_issue("closed", "critical", f"Not possible: no open road from {short(lg.from_name)} to {short(lg.to_name)} "
                                 f"because {lg.closed_pass} {'are' if ' and ' in lg.closed_pass else 'is'} usually shut on these dates", f"road-{lg.from_name}"))
    for a, b in zip(plan.legs, plan.legs[1:]):
        if a.arrive_day is None or b.depart_day is None:
            continue
        lands, leaves = (a.arrive_day, a.arrive_time), (b.depart_day, b.depart_time)
        if leaves < lands:
            issues.append(_issue("time", "critical", f"Not possible: you leave {short(b.from_name)} before you get there",
                                 f"leg-{b.from_name}"))
    return issues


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


def asked_for(legs: list[Any], state: dict[str, Any]) -> set[int]:
    """The legs whose route the traveller chose themselves."""
    forced = {x["key"] for x in (state.get("transit_report") or {}).get("legs", []) if x.get("forced")}
    return {i for i, lg in enumerate(legs) if f"{lg.from_name}→{lg.to_name}" in forced}


def dates(plan: TripPlan, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Can the whole trip be done in the days there are? Worked out from the real journeys, not from the day plan."""
    req, nights = plan.request, state.get("nights") or []
    last = planner.last_day(req, nights)
    if last is None or not plan.legs or len(nights) != len(plan.stops):
        return []
    now = planner.ways(plan.legs, nights, req.travelers, set(range(len(plan.legs))))[0]
    if now.days <= last + 1:
        return []
    if not (state.get("adjustments") or {}).get("fit_dates"):
        return [_issue("dates", "critical", f"The chosen journeys need {now.days} days, but the trip has {last + 1}", "dates",
                       {"action": "fit_dates"})]
    fixed = asked_for(plan.legs, state)
    quick = planner.ways(plan.legs, nights, req.travelers, fixed)[0]
    there = plan.legs[0]
    day, at = divmod(quick.first, planner.timeline.DAY)
    when = f"{req.start_date + dt.timedelta(days=day):%a %d %b}" if req.start_date else f"day {day + 1}"
    message = (f"Not possible in {last + 1} day{'s' * (last > 0)}: even the quickest way found reaches {short(there.to_name)} about "
               f"{planner.timeline.clock(at)} on {when}, and the whole trip needs at least {quick.days} days")
    if fixed and planner.ways(plan.legs, nights, req.travelers)[0].days <= last + 1:
        message += " with the route you asked for. Another route would fit"
    return [_issue("dates", "critical", message, "dates")]


def review(plan: TripPlan, state: dict[str, Any]) -> list[dict[str, Any]]:
    req, adj = plan.request, state.get("adjustments") or {}
    cannot = state.get("cannot")  # the way they asked to travel can't work, whatever other routes were found
    issues: list[dict[str, Any]] = [_issue("dates", "critical", cannot["why"], "road")] if cannot else dates(plan, state)
    for lg in plan.legs:  # an unknown time is not a time that fits
        if not lg.closed_pass and (not lg.pick or any(not x.duration_min for x in lg.pick.legs if x.mode.value != "walk")):
            issues.append(_issue("time", "warning", f"The travel time from {short(lg.from_name)} to {short(lg.to_name)} is unknown, "
                                 "so check that it fits your dates", f"unknown-{lg.from_name}"))

    # budget
    if over := plan.over_budget_inr:
        # A route the traveller asked for is theirs to change, not a saving for the critic to make. After the
        # adjustments below, a leg that still isn't the cheapest is there because the cheapest takes too long.
        fixed = asked_for(plan.legs, state)
        dearer = [lg for i, lg in enumerate(plan.legs) if lg.options and lg.chosen != 0 and i not in fixed]
        slow = bool(dearer) and bool(adj.get("fit_dates") or adj.get("cheapest_legs"))
        dearer = [] if slow else dearer
        severe = plan.total_inr > req.budget_inr * 1.1
        issues.append(_issue(
            "budget", "critical" if severe and dearer else "warning",
            f"Typical cost ₹{plan.total_inr:,} is ₹{over:,} over the ₹{req.budget_inr:,} budget"
            + ("; cheaper routes are available" if dearer else "; cheaper routes take too long for these dates" if slow else ""),
            "total", {"action": "cheapest_legs"} if dearer and not adj.get("cheapest_legs") else None))

    # fatigue
    for di, li in travel_days(plan):
        leg = plan.legs[li] if li < len(plan.legs) else None
        minutes = planner.total_minutes(leg.pick) if leg and leg.pick else 0
        if minutes < LONG_TRANSIT_MIN:
            continue
        day = plan.days[di]
        nxt = next((d for d in plan.days[di + 1:] if not d.title.startswith("On the way")), None)
        evening = any(i.startswith("Evening:") and "rest after" not in i for i in day.items)
        packed_next = bool(nxt and not nxt.title.startswith(("Travel to ", "Head home", "Arrive ")) and len(nxt.items) >= 3
                           and not any(i.startswith("Easy start") for i in nxt.items))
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
    still = {key(i): i for i in now}  # what is still wrong is told as it is now
    issues = [ReviewIssue(kind=i["kind"], severity=x["severity"], message=x["message"], fixed=revised and key(i) not in still)
              for i in first for x in [still.get(key(i), i)]]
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


def block(review_: PlanReview, found: list[dict[str, Any]]) -> None:
    """Add what `guard` did to the review; anything it couldn't remove marks the plan blocked."""
    review_.issues += [ReviewIssue(kind=i["kind"], severity=i["severity"], message=i["message"], fixed=bool(i["fix"]))
                       for i in sorted(found, key=lambda i: bool(i["fix"]))]
    too_long = next((i for i in review_.issues if i.kind == "dates" and not i.fixed), None)
    if too_long and not any(i["target"].startswith("road-") for i in found):
        review_.status, review_.summary = "blocked", too_long.message
    elif any(not i["fix"] for i in found):
        why = "there is no open road on these dates" if any(i["target"].startswith("road-") for i in found) else "the travel times don't add up"
        review_.status, review_.summary = "blocked", f"Not ready to use: {why}"
    elif found:
        review_.status = "revised"
        review_.summary = f"Removed {len(found)} thing{'s' * (len(found) > 1)} that couldn't be true. {review_.summary}"
