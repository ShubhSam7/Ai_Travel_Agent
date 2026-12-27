"""What to try when a trip doesn't fit its budget or its dates: cheaper, shorter, longer and closer choices. Worked out
in code from the plan's own routes, stays and prices, so no idea promises something the plan doesn't have."""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from typing import Any

from backend.app import money, planner, safety
from backend.app.models import TripIdea, TripPlan
from mcp_servers.common.geocode import Place, haversine_km
from mcp_servers.common.knowledge import load_yaml

MIN_SAVING = 200    # a smaller saving isn't worth a line
MIN_KM = 60         # nearer than this is a day out, not another trip
CLOSER = 0.8        # "closer" has to be clearly closer than where the trip goes now
GOOD_MONTH = 5      # the season score a suggested place needs, out of 10


def _short(name: str) -> str:
    return name.split(",")[0]


def _list(names: Iterable[str]) -> str:
    *most, last = names
    return f"{', '.join(most)} or {last}" if most else last


def for_trip(plan: TripPlan, nights: list[int], fixed: set[int], origin: Place, stops: list[Place], month: int,
             cannot: dict[str, Any] | None = None) -> list[TripIdea]:
    """`nights`: as planned, before long journeys cut them. `fixed`: legs whose route the traveller chose themselves.
    `cannot`: why it can't be done by road, when they asked for that (see roads.py)."""
    if cannot:
        found = [*_not_by_road(plan, nights), *_drive_later(plan, cannot, month)]
    elif plan.review and plan.review.status == "blocked":
        found = [*_open_road(plan, month), *_longer(plan, nights, fixed), *_fewer_stops(plan, stops, origin)]
    elif plan.over_budget_inr:
        found = _cheaper(plan, nights)
    else:
        return []
    return [*found, *_closer(plan, origin, stops, month)]


# ---------------------------------------------------------------- it costs too much

def _cheaper(plan: TripPlan, nights: list[int]) -> list[TripIdea]:
    over, found = plan.over_budget_inr, []

    def add(kind: str, what: str, saving: int, ask: str | None = None) -> None:
        if saving >= MIN_SAVING:
            left = over - saving
            end = "which brings it within your budget" if left <= 0 else f"still ₹{left:,} over"
            found.append((left <= 0, TripIdea(kind=kind, ask=ask, text=f"{what}: about ₹{saving:,} less, {end}.")))

    add(*_cheaper_routes(plan, nights))
    add(*_cheaper_stay(plan))
    for days, saving in _fewer_days(plan, nights):
        if saving >= over or days == _fewest_days(plan, nights):
            add("shorter", f"Make it {days} day{'s' * (days > 1)}", saving, f"Make it {days} days")
            break
    if not any(fits for fits, _ in found):
        found.append((False, TripIdea(kind="budget", text=f"Keep this trip and plan for about ₹{plan.total_inr:,}.",
                                      ask=f"Set the budget to {plan.total_inr}")))
    return [idea for _, idea in sorted(found, key=lambda x: not x[0])]  # what solves it comes first


def _cheaper_routes(plan: TripPlan, nights: list[int]) -> tuple[str, str, int, str | None]:
    """The cheapest routes that still get the traveller home in time, also where they asked for a dearer one."""
    travelers, last = plan.request.travelers, planner.last_day(plan.request, nights)
    if not plan.legs or len(nights) != len(plan.stops):
        return "cheaper", "", 0, None
    fits = [w for w in planner.ways(plan.legs, nights, travelers) if last is None or w.days <= last + 1]
    if not fits:
        return "cheaper", "", 0, None
    said, asks, saving = [], [], 0
    for i, (leg, k) in enumerate(zip(plan.legs, fits[-1].picks)):
        if not leg.pick or k >= len(leg.options) or leg.options[k] is leg.pick:
            continue
        less = planner.group_cost(leg.pick, travelers).mid - planner.group_cost(leg.options[k], travelers).mid
        if less <= 0:
            continue
        how, home = planner.kind(leg.options[k]), i == len(plan.legs) - 1 and i > 0
        said.append(f"the {how} {'home' if home else f'to {_short(leg.to_name)}'}")
        if i == 0 or home:  # the changes a chat message can make
            asks.append(f"the {how} {'back' if home else 'there'}")
        saving += less
    ask = f"Take {' and '.join(asks)}" if asks and len(asks) == len(said) else None
    return "cheaper", f"Take {' and '.join(said)}", round(saving, -1), ask


def _cheaper_stay(plan: TripPlan) -> tuple[str, str, int]:
    best = ("cheaper", "", 0)
    for st in plan.stops:
        cost = lambda s, st=st: planner._stay_cost(s, st.nights, plan.request.travelers).mid  # noqa: E731
        pick = next((s for s in st.stays if s.name == st.stay_pick), None)
        priced = [s for s in st.stays if s.price_per_night]
        if pick and pick.price_per_night and priced:
            other = min(priced, key=cost)
            if (less := round(cost(pick) - cost(other), -1)) > best[2]:
                best = ("cheaper", f"Stay at {other.name} in {_short(st.name)}", less)
    return best


def _fewest_days(plan: TripPlan, nights: list[int]) -> int:
    """The shortest this trip can be with the journeys it has: a night at every stop, and time to get home."""
    need = planner.ways(plan.legs, [min(n, 1) for n in nights], plan.request.travelers, set(range(len(plan.legs))))[0].days
    return max(need, len(plan.stops) + 1)


def _fewer_days(plan: TripPlan, nights: list[int]) -> list[tuple[int, int]]:
    """(days, saving) for every shorter length that still works, the longest first."""
    now = plan.request.days or len(plan.days)
    if not plan.legs or not now or len(nights) != len(plan.stops):
        return []
    part = lambda k: plan.cost_breakdown[k].mid if k in plan.cost_breakdown else 0  # noqa: E731
    slept = sum(s.nights for s in plan.stops)
    a_day = (part("Food") + part("Local travel & tickets")) / now + (part("Stay") / slept if slept else 0)
    return [(d, int(round((now - d) * a_day, -1))) for d in range(now - 1, _fewest_days(plan, nights) - 1, -1)]


# ---------------------------------------------------------------- it can't be done on these dates

def _longer(plan: TripPlan, nights: list[int], fixed: set[int]) -> list[TripIdea]:
    if not any(i.kind == "dates" and not i.fixed for i in plan.review.issues) or not plan.request.days:
        return []
    need = planner.ways(plan.legs, nights, plan.request.travelers, fixed)[0].days
    if need <= plan.request.days:
        return []
    return [TripIdea(kind="longer", ask=f"Make it {need} days",
                     text=f"Make it {need} days: the quickest way found needs {need - plan.request.days} more.")]


def _not_by_road(plan: TripPlan, nights: list[int]) -> list[TripIdea]:
    """The quickest way found that isn't the road, and the days it needs when it doesn't fit either."""
    days = plan.request.days
    if not days or not plan.legs or any(not lg.options for lg in plan.legs):
        return []
    quick = planner.ways(plan.legs, nights, plan.request.travelers)[0]
    how = {planner.kind(lg.options[k]) for lg, k in zip(plan.legs, quick.picks)}
    mode = next((m for m in ("flight", "train") if m in how), None)
    if not mode:
        return []
    what, ask = f"{'Fly' if mode == 'flight' else 'Take the train'} instead of driving", f"Go by {mode} instead of by road"
    if quick.days <= days:
        return [TripIdea(kind="route", ask=ask, text=f"{what}: that fits your {days} day{'s' * (days > 1)}.")]
    return [TripIdea(kind="route", ask=f"{ask} and make it {quick.days} days",
                     text=f"{what}, and make it {quick.days} days: the quickest way found needs {quick.days - days} more.")]


def _drive_later(plan: TripPlan, cannot: dict[str, Any], month: int) -> list[TripIdea]:
    """What it would take to drive after all. Only said, not offered as a change: the plan can't book a drive this long."""
    if not cannot["days"]:
        return []
    short = plan.request.days and cannot["days"] > plan.request.days
    opens = _opens(cannot["shut"] or "", month)
    if cannot["shut"] and not opens:
        return []
    what = " and ".join(filter(None, [f"allow at least {cannot['days']} days" if short else "",
                                      f"go in {calendar.month_name[opens]}, when the road is usually open" if opens else ""]))
    return [TripIdea(kind="later" if opens else "longer", text=f"To drive it, {what}.")]


def _fewer_stops(plan: TripPlan, stops: list[Place], origin: Place) -> list[TripIdea]:
    if len(stops) < 2:
        return []
    far = max(stops, key=lambda p: haversine_km(origin.lat, origin.lon, p.lat, p.lon))
    return [TripIdea(kind="shorter", text=f"Leave out {far.title}, the stop farthest from {origin.title}.", ask=f"Drop {far.title}")]


def _opens(names: str, month: int) -> int | None:
    """The first month after `month` when every pass in `names` is usually open."""
    shut = [p for p in load_yaml("seasons.yaml")["passes"] if p["name"] in names]
    return next((m for k in range(1, 12) if not any((m := (month - 1 + k) % 12 + 1) in p["closed"] for p in shut)), None) if shut else None


def _open_road(plan: TripPlan, month: int) -> list[TripIdea]:
    """The first month every pass that shuts these roads is usually open again."""
    names = " and ".join(lg.closed_pass for lg in plan.legs if lg.closed_pass and not lg.options)
    shut = [p for p in load_yaml("seasons.yaml")["passes"] if p["name"] in names]
    if (opens := _opens(names, month)) is None:
        return []
    name, over = calendar.month_name[opens], " and ".join(dict.fromkeys(p["name"] for p in shut))
    return [TripIdea(kind="later", text=f"Go in {name}, when the road over {over} is usually open.",
                     ask=f"Move the trip to {name}")]


# ---------------------------------------------------------------- somewhere closer

def _closer(plan: TripPlan, origin: Place, stops: list[Place], month: int) -> list[TripIdea]:
    """Known places in season, clearly closer than this trip's farthest stop. Says nothing about what they would cost."""
    if not stops:
        return []
    far = max(haversine_km(origin.lat, origin.lon, p.lat, p.lon) for p in stops)
    going = {n.lower() for p in stops for n in (p.title, p.name.split(",")[0])}
    avoid = " ".join(plan.request.brief.avoid).lower() if plan.request.brief else ""
    regions, found = load_yaml("seasons.yaml")["regions"], []
    for d in load_yaml("destinations.yaml"):
        km = haversine_km(origin.lat, origin.lon, *d["at"])
        names = {d["name"].lower(), d.get("place", d["name"]).lower()}
        snowed_in = d.get("high") and month in safety.WINTER | safety.HIGH_WINTER
        good = not snowed_in and regions.get(d["state"], {}).get("base", [0] * 12)[month - 1] >= GOOD_MONTH
        if good and MIN_KM <= km <= far * CLOSER and not names & going and not any(n in avoid for n in names):
            found.append((-len(set(plan.request.interests) & set(d["tags"])), d["tier"], km, d["name"]))
    names = [n for *_, n in sorted(found)[:3]]
    if not names:
        return []
    return [TripIdea(kind="closer", ask=f"Go to {names[0]} instead",
                     text=f"Go somewhere closer to {origin.title}, like {_list(names)}: less time and money on the road.")]


def outcome(plan: TripPlan) -> str:
    """What a chat change led to, in the same words and numbers the page shows."""
    if plan.review and plan.review.status == "blocked":
        head = plan.review.summary.rstrip(".") + "."
    else:
        head = money.budget_line(plan) or (f"The new version is ready: a typical total of ₹{plan.total_inr:,}." if plan.total_inr
                                           else "The new version is ready.")
    return "\n".join([head, *(["What you could do:"] if plan.ideas else []), *(f"- {i.text}" for i in plan.ideas)])
