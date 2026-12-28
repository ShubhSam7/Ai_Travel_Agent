"""Planning helpers: transport options, night allocation, visiting order, stay choice, budget and day-by-day.

The LangGraph planning graph (backend/app/graph) calls these deterministic helpers for the facts and numbers, and the
LLM agents (narrator, intake, chat, refine) reason on top. `plan_trip` is the entry point the API uses.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from backend.app import money, safety, timeline
from backend.app.config import get_settings
from backend.app.models import (
    Activity, CostBand, DayPlan, GroupTrip, Insight, InsightType, Leg, MetroInfo, Mode, RouteOption,
    SeasonVerdict, Stay, StayKind, StopPlan, StopRequest, TravelLeg, TripPlan, TripRequest, WebFind,
)
from mcp_servers.common import flights
from mcp_servers.common.geocode import Place, geocode, haversine_km
from mcp_servers.common.knowledge import load_yaml
from mcp_servers.geo import logic as geo
from mcp_servers.rail import railradar
from mcp_servers.rail import server as rail
from mcp_servers.research import logic as research
from mcp_servers.stays import logic as stays
from mcp_servers.weather import logic as weather

log = logging.getLogger("planner")

# (step key, status: running|done|warn|error, message, label shown in the UI)
Emit = Callable[..., Awaitable[None]]
PER_DAY = {"relaxed": 2, "moderate": 3, "packed": 4}


# ---------------------------------------------------------------- suggestions

def suggest_destinations(month: int, interests: list[str], budget_per_person_day: int | None = None, top: int = 5) -> list[dict]:
    seasons = load_yaml("seasons.yaml")
    wanted = set(weather.canonical_interests(interests))
    out = []
    for d in load_yaml("destinations.yaml"):
        region = seasons["regions"].get(d["state"], seasons["defaults"])
        score = float(region["base"][month - 1])
        reasons = list(region.get("notes", {}).get(month, []))[:1]
        overlap = wanted & set(d["tags"])
        score += 1.5 * len(overlap)
        closed = [i for i in overlap if month in region.get("closed", {}).get(i, [])]
        score -= 2.5 * len(closed)
        if closed:
            reasons.append(f"{', '.join(closed)} usually closed this month")
        if budget_per_person_day and budget_per_person_day < 1500 and d["tier"] == 3:
            score -= 2
            reasons.append("pricey for this budget")
        if overlap:
            reasons.insert(0, f"good for {', '.join(sorted(overlap))}")
        out.append({"name": d["name"], "place": d.get("place", d["name"]), "state": d["state"],
                    "score": round(score, 1), "tags": d["tags"], "reasons": reasons})
    return sorted(out, key=lambda x: -x["score"])[:top]


# ---------------------------------------------------------------- transport

def _leg(d: dict) -> Leg:
    return Leg(**{k: v for k, v in d.items() if k in Leg.model_fields})


def _code(label: str) -> str | None:
    m = re.search(r"\(([A-Z]{2,5})\)\s*$", label)
    return m.group(1) if m else None


def group_cost(opt: RouteOption, travelers: int) -> CostBand:
    """Rail/bus/flight fares are per person; a cab is per car (4 seats)."""
    lo = hi = 0
    for leg in opt.legs:
        n = math.ceil(travelers / 4) if leg.mode is Mode.cab else travelers
        lo += leg.cost.low_inr * n
        hi += leg.cost.high_inr * n
    return CostBand(low_inr=lo, high_inr=hi)


def total_minutes(opt: RouteOption) -> int:
    return opt.duration_min


class _NoStation(Exception):
    """A train ends at a station we can't place on the map (e.g. renamed since 2016)."""


class RoadClosed(Exception):
    """The only road goes over a pass that is shut in the travel month."""


async def _last_mile(station_code: str | None, dest: Place, reverse: bool = False,
                     fallback_code: str | None = None, month: int | None = None) -> Leg | None:
    """Road leg between a station and the place (station → place, or place → station when `reverse`).
    None when the station is within walking distance. A station renamed since the 2016 list
    (Kathua → MSKT) is placed at `fallback_code`, the station we searched from; with neither known,
    raises _NoStation so the option is dropped rather than shown without its road leg."""
    st = (rail.src().get(station_code) if station_code else None) or (
        rail.src().get(fallback_code) if fallback_code else None)
    if not st or st.lat is None:
        raise _NoStation(station_code)
    st_place = Place(st.name, st.lat, st.lon, st.state, "IN")
    return await (_road_leg(dest, st_place, month) if reverse else _road_leg(st_place, dest, month))


async def _road_leg(a: Place, b: Place, month: int | None = None) -> Leg | None:
    """Cab (or bus over 60 km) between a station/airport and a place; None within 3 km. Raises RoadClosed when the
    road is shut in `month`, so the option that needs it is dropped."""
    if haversine_km(a.lat, a.lon, b.lat, b.lon) < 3:
        return None
    r = await geo.road_route(a, b, month=month)
    if r.get("closed"):
        raise RoadClosed(f"{a.label} → {b.label}: {r['closed']} is shut")
    km = r["distance_km"]
    use_bus = km > 60 and r["bus_options"]
    leg = _leg(r["bus_options"][0] if use_bus else r["cab_options"][1])  # [0]: ordinary state bus
    leg.notes = (f"{'Bus' if use_bus else 'Cab'} {km:.0f} km, ~{r['drive_hours']} h"
                 + (" · hill road, keep buffer" if r["notes"] else "") + (f" · {r['detour']}" if r.get("detour") else ""))
    return leg


def _late_arrival(train: Leg, onward: Leg | None) -> None:
    """Warn when a train gets in late at night and a long road stretch still follows."""
    m = re.match(r"Arrives (\d\d):", train.notes or "")
    if onward and m and (int(m.group(1)) >= 21 or int(m.group(1)) < 5) and (onward.duration_min or 0) > 60:
        onward.notes = f"{onward.notes} · ⚠ train arrives late: stay near the station, go on in the morning"


def _station(label: str) -> str | None:
    return _code(label) if label else None


async def transport_options(origin: str, origin_p: Place, dest: str, dest_p: Place, travelers: int, reverse: bool = False,
                            on: dt.date | None = None, month: int | None = None) -> list[RouteOption]:
    """Candidate routes from `origin` to `dest`, labelled Cheapest / Fastest / Comfort.
    `on` (travel date) lets the RailRadar check flag trains that don't run that day. Its month (or `month`, when the
    date is open) keeps out every option that needs a road over a pass shut then."""
    month = on.month if on else month
    candidates: list[RouteOption] = []

    rail_res = await rail.trains_between(origin, dest, limit=6, date=on.isoformat() if on else None)
    searched_from = _station((rail_res.get("origin_stations") or [""])[0])
    searched_to = _station((rail_res.get("destination_stations") or [""])[0])

    async def train_option(t: dict, to_fallback: str | None, from_fallback: str | None) -> RouteOption | None:
        train = _leg(t)
        try:
            lm = await _last_mile(_code(t["to_place"]), dest_p, fallback_code=to_fallback, month=month)
            fm = await _last_mile(_code(t["from_place"]), origin_p, reverse=True, fallback_code=from_fallback, month=month)
        except (_NoStation, RoadClosed) as e:
            log.info("dropping train %s: no way to or from the station (%s)", train.operator, e)
            return None
        _late_arrival(train, lm)
        return RouteOption(label="train", legs=[x for x in (fm, train, lm) if x])

    async def hub_option(v: dict, from_fallback: str | None, to_fallback: str | None) -> RouteOption | None:
        t1, t2 = _leg(v["trains"][0]), _leg(v["trains"][1])
        hub = v["hub"]
        w = v["wait_min"]
        arrive_at, leave_from = t1.to_place, t2.from_place
        notes = f"Wait {w // 60} h {w % 60:02d} min at {hub.rsplit(' (', 1)[0]}"
        if _code(arrive_at) != _code(leave_from):  # same city, different terminal (Aishbagh → Gomti Nagar)
            a_st, b_st = rail.src().get(_code(arrive_at) or ""), rail.src().get(_code(leave_from) or "")
            km = (f" (~{haversine_km(a_st.lat, a_st.lon, b_st.lat, b_st.lon) * 1.3:.0f} km by cab or auto)"
                  if a_st and b_st and a_st.lat and b_st.lat else " by cab or auto")
            notes += f" · ⚠ change stations: {arrive_at.rsplit(' (', 1)[0]} → {leave_from.rsplit(' (', 1)[0]}{km}"
        if v.get("long_wait"):
            notes += " · long wait: rest at the station's retiring room or a nearby hotel"
        wait = Leg(mode=Mode.walk, from_place=arrive_at, to_place=leave_from, duration_min=w,
                   cost=CostBand(low_inr=0, high_inr=0), operator="Change trains", notes=notes)
        try:
            fm = await _last_mile(_code(t1.from_place), origin_p, reverse=True, fallback_code=from_fallback, month=month)
            lm = await _last_mile(_code(t2.to_place), dest_p, fallback_code=to_fallback, month=month)
        except (_NoStation, RoadClosed) as e:
            log.info("dropping hub route via %s: no way to or from the station (%s)", hub, e)
            return None
        _late_arrival(t2, lm)
        return RouteOption(label="train", legs=[x for x in (fm, t1, wait, t2, lm) if x])

    for t in rail_res["trains"][:4]:
        if opt := await train_option(t, searched_to, searched_from):
            candidates.append(opt)
    for v in rail_res.get("via_railheads", [])[:2]:
        if opt := await train_option(v["trains"][0], _station(v["railhead"]), searched_from):
            candidates.append(opt)
    for v in rail_res.get("via_hubs", [])[:3]:  # no direct train: two trains, one change at a big junction
        if opt := await hub_option(v, searched_from, searched_to):
            candidates.append(opt)

    road = await geo.road_route(origin_p, dest_p, month=month)
    if fe := flights.estimate(origin_p, dest_p, on, travelers, road_km=road["distance_km"]):
        fly = Leg(mode=Mode.flight, from_place=fe.origin.label, to_place=fe.dest.label, duration_min=fe.minutes,
                  cost=fe.cost, operator=f"Flight {fe.origin.code} → {fe.dest.code}" + (" (1 stop)" if fe.stops else ""),
                  booking_url=fe.booking_url, notes=fe.notes)
        try:
            to_air, from_air = await _road_leg(origin_p, fe.origin.place, month), await _road_leg(fe.dest.place, dest_p, month)
            candidates.append(RouteOption(label="flight", legs=[x for x in (to_air, fly, from_air) if x]))
        except RoadClosed as e:
            log.info("dropping flight %s: %s", fly.operator, e)
    detour = f" · {road['detour']}" if road.get("detour") else ""
    if road["bus_options"] and road["distance_km"] < 1200:
        overnight = road["distance_km"] > 350 and not detour
        bus = _leg(road["bus_options"][-1 if overnight else 0])
        bus.notes = (f"Overnight AC sleeper likely · {road['distance_km']:.0f} km" if overnight and bus.operator == "ac_sleeper"
                     else f"Ordinary state bus, through the night · likely a change on the way · {road['distance_km']:.0f} km" if overnight
                     else f"State or private bus{'' if detour else ', daytime'} · {road['distance_km']:.0f} km, ~{road['drive_hours']} h{detour}")
        candidates.append(RouteOption(label="bus", legs=[bus]))
    if road["cab_options"] and road["distance_km"] < 700:
        cab = _leg(road["cab_options"][1])
        cab.notes = f"Private sedan, door to door · {road['distance_km']:.0f} km, ~{road['drive_hours']} h{detour}"
        candidates.append(RouteOption(label="cab", legs=[cab]))

    if not candidates:
        return []
    try:  # live check of 2016-snapshot trains (times, running days); skipped quietly without a key or quota
        await railradar.verify_options(candidates, on)
    except Exception as e:
        log.warning("RailRadar check failed: %s", e)
    # Trains RailRadar says are gone (or no longer serve these stations) only show if nothing else exists.
    gone = ("not in RailRadar's current timetable", "no longer runs between these stations")
    current = [o for o in candidates if not any(g in (l.notes or "") for l in o.legs for g in gone)]
    candidates = current or candidates

    # A small town with a poor direct train: think like a local and go through the nearest big city.
    from . import gateways  # it uses this module's helpers

    # Direct = one train that really serves both places; a train to a far junction plus a long bus is not.
    direct = [l.duration_min or 0 for o in candidates for l in o.legs if l.mode is Mode.train
              and sum(x.mode is Mode.train for x in o.legs) == 1 and total_minutes(o) - (l.duration_min or 0) <= 90]
    by_train = min((total_minutes(o) for o in candidates if o.label == "train"), default=None)
    featured = None
    if why := gateways.why_not_direct(origin_p.title, dest_p.title, direct,
                                      [t["days_per_week"] for t in rail_res["trains"] if t.get("days_per_week")]):
        try:
            found = await gateways.options(origin, origin_p, dest, dest_p, on, travelers, why, hub_option, month)
            await railradar.verify_options(found, on)
            found = [o for o in found if not any(g in (l.notes or "") for l in o.legs for g in gone)
                     and (o.label == "flight" or by_train is None or total_minutes(o) <= by_train)]  # no slower train changes
            # The plain two-train search may have found the same trains: keep the one that explains itself.
            trains = lambda o: [l.operator for l in o.legs if l.mode is Mode.train]  # noqa: E731
            same = [trains(o) for o in found if o.label != "flight"]
            candidates = [o for o in candidates if not trains(o) or trains(o) not in same]
        except Exception as e:  # an extra idea, never a reason to lose the leg
            log.warning("gateway search failed for %s → %s: %s", origin, dest, e)
            found = []
        if found:
            best = min(found, key=total_minutes)
            rare = bool(direct) and min(direct) <= gateways.SLOW_MIN  # fast enough, but not every day
            if by_train is None or rare or total_minutes(best) <= by_train - gateways.SAVES_MIN:
                featured = best
                # The plain flight option through the same idea, only slower (a long bus to the airport), adds nothing.
                candidates = [o for o in candidates if not (o.label == "flight" and best.label == "flight"
                                                            and total_minutes(o) >= total_minutes(best))]
            candidates += found
    picked: dict[str, RouteOption] = {}
    cheapest = min(candidates, key=lambda o: group_cost(o, travelers).mid)
    picked["Cheapest"] = cheapest
    fastest = min(candidates, key=total_minutes)
    if fastest is not cheapest:
        picked["Fastest"] = fastest
    comfort = min((o for o in candidates if o is not cheapest and o is not fastest and not o.via
                   and (o.label in ("cab", "flight") or any("2A" in (l.notes or "") or "3A" in (l.notes or "") for l in o.legs))),
                  key=total_minutes, default=None)
    if comfort:
        picked["Comfort"] = comfort
    if featured and not any(o is featured for o in picked.values()):
        picked[f"Via {featured.via}"] = featured
    return [RouteOption(label=k, legs=v.legs, group_cost=group_cost(v, travelers), via=v.via, note=v.note)
            for k, v in picked.items()]


def kind(o: RouteOption) -> str:
    """flight / train / bus / cab: what kind of journey this is (a cab to the airport doesn't make a flight a cab ride)."""
    modes = {x.mode for x in o.legs} - {Mode.walk}
    for m in (Mode.flight, Mode.train, Mode.bus):
        if m in modes:
            return m.value
    return next(iter(modes), Mode.cab).value


async def via_route(a: str, ap: Place, via: str, vp: Place, b: str, bp: Place, first: Mode | None, then: Mode | None,
                    travelers: int, on: dt.date | None = None, month: int | None = None) -> RouteOption | None:
    """The journey the traveller described: `first` to `via`, then `then` on to the end ("train to Delhi, then a cab to
    Sangla"). The quickest of each kind; None when either part has none."""
    def best(opts: list[RouteOption], mode: Mode | None) -> RouteOption | None:
        return min((o for o in opts if mode is None or kind(o) == mode.value), key=total_minutes, default=None)

    one = best(await transport_options(a, ap, via, vp, travelers, on=on, month=month), first)
    if one is None:
        return None
    day = timeline.span(one.legs)[1] // timeline.DAY  # an overnight train arrives next day
    for _ in range(2):
        two = best(await transport_options(via, vp, b, bp, travelers, on=on + dt.timedelta(days=day) if on else None, month=month), then)
        if two is None:
            return None
        k = next((i for i, x in enumerate(two.legs) if timeline.departs_at(x) is not None), None)
        if not on or k is None:
            break
        # The onward train may have left before they get there: then they take the next day's, so search that day.
        real = (timeline.schedule([*one.legs, *two.legs])[len(one.legs) + k][0] // timeline.DAY
                - timeline.schedule(two.legs)[k][0] // timeline.DAY)
        if real == day:
            break
        day = real
    town, legs = vp.name, [*one.legs, *two.legs]
    k = len(one.legs)
    # A ride across town to the city centre, then a cab out of town: one ride from the station.
    if k > 1 and legs[k - 1].mode is legs[k].mode and legs[k].mode in (Mode.cab, Mode.bus):
        a, b = legs[k - 1], legs[k]
        legs[k - 1: k + 1] = [b.model_copy(update={"from_place": a.from_place, "duration_min": (a.duration_min or 0) + (b.duration_min or 0)})]
    return RouteOption(label=f"Via {town}", legs=legs, via=town,
                       note=f"As you asked: {kind(one)} to {town}, then {kind(two)} to {bp.name}.")


# ---------------------------------------------------------------- plan

def _month(req: TripRequest) -> int:
    return (req.start_date or dt.date.today() + dt.timedelta(days=30)).month


def allocate_nights(stops: list[StopRequest], days: int | None) -> list[int]:
    """Nights per stop. Given nights are kept; the rest share the remaining nights (≥1 each)."""
    given = [s.nights for s in stops]
    if all(n is not None for n in given):
        return [int(n) for n in given]  # type: ignore[arg-type]
    total = (days - 1) if days else 2 * len(stops)
    free = [i for i, n in enumerate(given) if n is None]
    left = max(total - sum(n for n in given if n is not None), len(free))
    base, extra = divmod(left, len(free))
    out = [n if n is not None else 0 for n in given]
    for k, i in enumerate(free):
        out[i] = base + (1 if k < extra else 0)
    return out


def best_order(origin: Place, stops: list[Place]) -> list[int]:
    """Visiting order (indices) minimising straight-line distance of origin → stops → origin."""
    from itertools import permutations

    if len(stops) <= 1:
        return list(range(len(stops)))
    if len(stops) > 7:  # too many permutations: nearest-neighbour
        order, cur, left = [], origin, list(range(len(stops)))
        while left:
            nxt = min(left, key=lambda i: haversine_km(cur.lat, cur.lon, stops[i].lat, stops[i].lon))
            order.append(nxt)
            left.remove(nxt)
            cur = stops[nxt]
        return order

    def length(order: tuple[int, ...]) -> float:
        pts = [origin, *[stops[i] for i in order], origin]
        return sum(haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(pts, pts[1:]))

    return list(min(permutations(range(len(stops))), key=length))


def _pick_stay(all_stays: list[Stay], per_night_budget: float | None) -> Stay | None:
    if not all_stays:
        return None
    if per_night_budget is None:
        return next((s for s in all_stays if s.kind in (StayKind.homestay, StayKind.guest_house)), all_stays[0])
    affordable = [s for s in all_stays if s.price_per_night and s.price_per_night.mid <= per_night_budget]
    pool = affordable or sorted(all_stays, key=lambda s: s.price_per_night.mid if s.price_per_night else 0)
    return max(pool, key=lambda s: s.price_per_night.mid if s.price_per_night else 0) if affordable else pool[0]


def _stay_cost(stay: Stay | None, nights: int, travelers: int) -> CostBand:
    if not stay or not stay.price_per_night or nights <= 0:
        return CostBand(low_inr=0, high_inr=0)
    units = travelers if stay.kind is StayKind.hostel else math.ceil(travelers / 2)
    return CostBand(low_inr=stay.price_per_night.low_inr * nights * units, high_inr=stay.price_per_night.high_inr * nights * units)


def _cluster_days(acts: list[Activity], n_days: int, per_day: int) -> list[list[Activity]]:
    """Greedy nearest-neighbour grouping so each day's stops are close to each other.
    Treks/peaks far from town get a day of their own."""
    # Food places are listed under "Things to do", not scheduled as the day's sights.
    pool = [a for a in acts if a.season_ok and a.lat is not None and a.category != "food"]
    days: list[list[Activity]] = []
    big = [a for a in pool if a.category == "trek" and (a.distance_km or 0) > 8]
    for a in big[: max(0, n_days // 2)]:
        days.append([a])
        pool.remove(a)
    while pool and len(days) < n_days:
        seed = pool.pop(0)
        group = [seed]
        pool.sort(key=lambda x: haversine_km(seed.lat, seed.lon, x.lat, x.lon))
        while pool and len(group) < per_day:
            group.append(pool.pop(0))
        days.append(group)
    return days


def _prose(text: str, sentences: int = 2) -> str:
    """First sentences of a Wikivoyage section, skipping listing lines ("1 Clark's Restaurant, ☏ ...")."""
    lines = [ln.strip() for ln in text.splitlines()
             if ln.strip() and not re.match(r"^\d", ln.strip()) and "☏" not in ln and not ln.strip().startswith("=")
             and not re.search(r"\d{1,2}(:\d\d)?\s?(AM|PM)", ln)]  # opening hours ⇒ a listing
    parts = re.split(r"(?<=[.!?])\s+", " ".join(lines))
    return " ".join(parts[:sentences])[:320]


def guide_tips(guide: dict | None) -> list[Insight]:
    out: list[Insight] = []
    if not guide:
        return out
    for section, itype in (("Stay safe", InsightType.warning), ("Eat", InsightType.food), ("Get around", InsightType.tip)):
        text = guide["sections"].get(section)
        if text and (prose := _prose(text)):
            out.append(Insight(type=itype, place=guide["title"], text=prose, source_url=guide["url"], source="wikivoyage"))
    return out


def _add(a: CostBand, b: CostBand) -> CostBand:
    return CostBand(low_inr=a.low_inr + b.low_inr, high_inr=a.high_inr + b.high_inr)


ZERO = CostBand(low_inr=0, high_inr=0)


def _leg_text(o: RouteOption | None, fallback: str) -> list[str]:
    if not o:
        return [fallback]
    return [f"{l.mode.value.title()}: {l.from_place} → {l.to_place}"
            + (f", dep {l.depart}" if l.depart else "")
            + (f" ({l.operator})" if l.operator and l.mode is Mode.train else "") for l in o.legs]


MORNING_ARRIVAL = 11 * 60    # in by now: the arrival day still has sights
USEFUL_ARRIVAL = 14 * 60     # later than this, a one-night stop is only an evening there
REAL_TIME = 3 * 60           # waking time a stop needs before the traveller moves on
OVERNIGHT_FROM = 15 * 60     # a journey home that starts after this on the last day may end the next morning
EVENING_CUTOFF = 18 * 60     # in from this time: no evening plans


@dataclass
class _Visit:
    leave: int            # trip day the journey to this stop starts
    arrive_day: int
    at: int | None        # arrival, minutes past midnight; None when no route was found
    until: int            # trip day the traveller moves on


def last_day(req: TripRequest, nights: list[int]) -> int | None:
    """The trip day (0 = first) the traveller has to be home by; None when they set no length."""
    return max(req.days - 1, sum(nights)) if req.days else None


def _span(o: RouteOption | None) -> tuple[int, int] | None:
    return timeline.span(o.legs) if o else None


def _moves_on(at: int, onward: RouteOption | None, wants_time: bool) -> int:
    """The first day the traveller can go on after arriving `at`: never the same day, and not before they had some
    waking hours in the place."""
    day = at // timeline.DAY + 1
    if wants_time and onward:
        while timeline.awake(at, day * timeline.DAY + timeline.latest_start(onward.legs)) < REAL_TIME:
            day += 1
    return day


def _travel_length(home: tuple[int, int] | None) -> int:
    """How many days before the last day the journey home has to start."""
    if home is None or (home[0] >= OVERNIGHT_FROM and home[1] <= timeline.DAY + MORNING_ARRIVAL):
        return 0
    return home[1] // timeline.DAY


@dataclass
class Fit:
    """One way through the whole trip: the option for each leg, and the shortest trip it makes possible."""
    picks: list[int]
    cost: int
    end: int    # when the last journey so far arrives, minutes from the start of the first day
    first: int  # ... and when the first one does
    days: int   # days the whole trip needs


def _choices(leg: TravelLeg, fixed: bool) -> list[int | None]:
    if not leg.options:
        return [None]
    if fixed:
        return [leg.chosen if 0 <= leg.chosen < len(leg.options) else 0]
    timed = [k for k, o in enumerate(leg.options) if all(x.duration_min for x in o.legs if x.mode is not Mode.walk)]
    return timed or list(range(len(leg.options)))


def ways(legs: list[TravelLeg], nights: list[int], travelers: int, fixed: set[int] = frozenset()) -> list[Fit]:
    """The combinations of the routes found that are worth having, from the quickest trip to the cheapest. `fixed` legs
    keep their pick (the traveller asked for that route). It works leg by leg and drops whatever is both later and
    dearer, so a long trip stays quick to check."""
    best = [Fit([], 0, 0, 0, 0)]
    for i, leg in enumerate(legs):
        found = []
        for s in best:
            for k in _choices(leg, i in fixed):
                o = leg.options[k] if k is not None else None
                day = _moves_on(s.end, o, nights[i - 1] > 0) if i else 0
                span = _span(o)
                end = day * timeline.DAY + (span[1] if span else 0)
                found.append(Fit([*s.picks, k or 0], s.cost + (group_cost(o, travelers).mid if o else 0), end,
                                 s.first if i else end, day + _travel_length(span) + 1))
        late = (lambda f: f.days) if i == len(legs) - 1 else (lambda f: f.end)
        best = []
        for f in sorted(found, key=lambda f: (late(f), f.cost, f.end)):
            if not best or f.cost < best[-1].cost:
                best.append(f)
    return best


def _travel_days(stops: list[StopPlan], legs: list[TravelLeg], last: int | None = None) -> tuple[list[_Visit], int, tuple[int, int] | None]:
    """Walk the trip leg by leg: nobody moves on before the day after they arrive, or before they had time there.
    With a `last` day, stays are cut short so the traveller is home by then, where that is possible.
    Returns the visits, the day the traveller heads home and when that journey leaves and arrives."""
    opts = [leg.pick for leg in legs]
    after = lambda i: opts[i + 1] if i + 1 < len(opts) else None  # noqa: E731
    spare = max(last - sum(s.nights for s in stops), 0) if last is not None else 0  # days no stop has claimed
    latest = [last] * len(stops)  # the last day to leave each stop and still be home in time
    if last is not None and stops:
        latest[-1] = last - _travel_length(_span(after(len(stops) - 1)))
        for i in range(len(stops) - 1, 0, -1):
            arrives = (_span(opts[i]) or (0, 0))[1] if i < len(opts) else 0
            latest[i - 1] = latest[i] - _moves_on(arrives, after(i), stops[i].nights > 0)

    def go(i: int, day: int) -> tuple[int, int] | None:
        leg = legs[i] if 0 <= i < len(legs) else None
        s = timeline.span(leg.pick.legs) if leg and leg.pick else None
        if s is None:
            return None
        out = (s[0] + day * timeline.DAY, s[1] + day * timeline.DAY)
        leg.depart_day, leg.depart_time = out[0] // timeline.DAY, timeline.clock(out[0])
        leg.arrive_day, leg.arrive_time = out[1] // timeline.DAY, timeline.clock(out[1])
        return out

    visits: list[_Visit] = []
    leave = planned = 0
    for i, st in enumerate(stops):
        j = go(i, leave)
        arrive_day = j[1] // timeline.DAY if j else leave
        planned += st.nights
        # Nights asked for are spent there: a night lost on the road comes out of the days still free.
        extra = min(spare, max(arrive_day + st.nights - planned, 0))
        spare, planned = spare - extra, planned + extra
        until = max(planned if latest[i] is None else min(planned, latest[i]),
                    _moves_on(j[1], after(i), st.nights > 0) if j else arrive_day + 1)
        visits.append(_Visit(leave, arrive_day, j[1] % timeline.DAY if j else None, until))
        leave = until
    return visits, leave, go(len(legs) - 1, leave) if len(legs) > len(stops) else None


def compose(req: TripRequest, stops: list[StopPlan], legs: list[TravelLeg], group_trips: list[GroupTrip] | None = None,
            origin_metro: MetroInfo | None = None) -> TripPlan:
    """Budget, stay choice per stop, and a day-by-day plan across all stops."""
    travelers = req.travelers
    last = last_day(req, [s.nights for s in stops])
    visits, home_leave, home = _travel_days(stops, legs, last)
    planned_nights = sum(s.nights for s in stops) if last is None else last
    home_day = max(home[1] // timeline.DAY if home else home_leave, home_leave)
    n_days = home_day + 1
    start = req.start_date

    def date_for(i: int) -> dt.date | None:
        return start + dt.timedelta(days=i) if start else None

    def when(i: int) -> str:
        return f"{date_for(i):%a %d %b}" if start else f"day {i + 1}"

    time_warnings: list[str] = []
    for st, v in zip(stops, visits):
        short, asked = st.name.split(",")[0], st.nights
        # A stop with no nights asked for that is reached the same day stays a pass-through.
        st.nights = 0 if not asked and v.arrive_day == v.leave else v.until - v.arrive_day
        st.arrive = date_for(v.arrive_day)
        if v.at is None:
            continue
        if v.until - v.arrive_day <= 1 and v.at > USEFUL_ARRIVAL:
            time_warnings.append(f"Little time in {short}: you arrive about {timeline.clock(v.at)} on {when(v.arrive_day)} "
                                 "and leave the next day. One more day would help.")
        elif st.nights < asked:
            time_warnings.append(f"The journeys take up part of the trip, so you get {st.nights} night{'s' * (st.nights != 1)} "
                                 f"in {short}, not {asked}.")
    if home and home_day > planned_nights:
        late, back = home_day - planned_nights, f"You get home about {timeline.clock(home[1])} on {when(home_day)}, "
        time_warnings.append(back + "the morning after your last day." if home_leave + _travel_length(_span(legs[-1].pick)) <= planned_nights
                             else back + f"{late} day{'s' * (late > 1)} after your planned last day. Add days or choose a closer place.")
    total_nights = sum(s.nights for s in stops)

    transport = ZERO
    for leg in legs:
        if leg.options:
            transport = _add(transport, group_cost(leg.pick, travelers))

    food_tier = "budget"
    if req.budget_inr:
        per_pp_day = req.budget_inr / travelers / n_days
        food_tier = "premium" if per_pp_day > 6000 else "moderate" if per_pp_day > 2500 else "budget"
    f_lo, f_hi = load_yaml("fares.yaml")["food_per_person_per_day"][food_tier]
    food = CostBand(low_inr=f_lo * n_days * travelers, high_inr=f_hi * n_days * travelers)
    local = CostBand(low_inr=300 * n_days * travelers, high_inr=800 * n_days * travelers)

    per_night_budget = None
    if req.budget_inr and total_nights:
        left = req.budget_inr - transport.mid - food.mid - local.mid
        per_night_budget = max(left, 0) / total_nights / max(1, math.ceil(travelers / 2))
    stay_total = ZERO
    for st in stops:
        pick = _pick_stay(st.stays, per_night_budget)
        st.stay_pick = pick.name if pick else None
        stay_total = _add(stay_total, _stay_cost(pick, st.nights, travelers))
    total = _add(_add(transport, food), _add(local, stay_total))

    warnings: list[str] = list(time_warnings)
    for st in stops:
        if st.season and st.season.label in ("Avoid", "Mixed"):
            reasons = "; ".join(r for r in st.season.reasons[:2] if r)
            warnings.append(f"{st.name.split(',')[0]}: season is {st.season.label} ({st.season.score}/10)"
                            + (f" — {reasons}" if reasons else ""))
    typical = money.rounded(total.low_inr, total.high_inr)
    if req.budget_inr:
        if total.low_inr > req.budget_inr:
            warnings.append(f"Over budget: even the lowest estimate (₹{total.low_inr:,}) exceeds ₹{req.budget_inr:,}. "
                            "Try fewer days or stops, hostels, or closer places.")
        elif typical > req.budget_inr:
            warnings.append(f"Over budget: typical cost ₹{typical:,} is ₹{typical - req.budget_inr:,} over your ₹{req.budget_inr:,}. "
                            "Stick to the cheapest options or cut a day.")
    for leg in legs:
        if not leg.options and leg.closed_pass:
            warnings.append(f"No open road from {leg.from_name.split(',')[0]} to {leg.to_name.split(',')[0]}: {leg.closed_pass} "
                            f"{'are' if ' and ' in leg.closed_pass else 'is'} usually shut by snow on your dates. Travel in summer, look for a flight, or choose another place.")
        elif not leg.options:
            warnings.append(f"No train/bus route found automatically for {leg.from_name.split(',')[0]} → "
                            f"{leg.to_name.split(',')[0]} — check flights or nearby hubs.")
    going = [req.destination or "", *(s.place for s in req.stops), *([req.brief.region.name] if req.brief and req.brief.region else [])]
    for st in stops:  # nothing unsafe goes further: not to the day plan, the summary or the chat
        own = {n.strip(" )").lower() for name in (st.name, *going) for n in name.split(",")[0].split(" (")}  # "Spiti" is where they are going, not a shut sight
        st.left_out = [a.name for a in st.activities if not a.season_ok and a.name.lower() not in own]
        st.activities = [a for a in st.activities if a.season_ok]
        if n := len(st.left_out):
            warnings.append(f"Left out {n} place{'s' * (n > 1)} near {st.name.split(',')[0]}: closed, or access on your "
                            "dates is unknown. Check locally before adding anything.")

    # ---- day by day
    per_day = PER_DAY.get(req.pace.value, 3)
    daily_food = food.mid // max(n_days, 1)
    daily_local = local.mid // max(n_days, 1)
    nightly = stay_total.mid // max(total_nights, 1)
    days: list[DayPlan] = []

    def add(i: int, title: str, items: list[str], stay: str | None, cost: int) -> None:
        days.append(DayPlan(day=i + 1, date=date_for(i), title=title, items=items, stay=stay, est_cost_inr=cost))

    for si, (st, v) in enumerate(zip(stops, visits)):
        leg = legs[si] if si < len(legs) else None
        opt = leg.pick if leg else None
        short = st.name.split(",")[0]
        check_in = f"Check in: {st.stay_pick or 'your stay'}"
        arrives = [f"Arrive in {short} about {timeline.clock(v.at)}"] if v.at is not None else []
        early = v.arrive_day > v.leave and v.at is not None and v.at <= MORNING_ARRIVAL and v.arrive_day < v.until
        sight_days = v.until - v.arrive_day - 1 + early
        groups = _cluster_days(st.activities, max(sight_days, 1), per_day)
        evening = groups.pop(0) if not sight_days and groups else []
        evenings = [f"Evening: {a.name}" for a in evening[:2]] if v.at is None or v.at < EVENING_CUTOFF else []
        items = (["Check out"] if si > 0 else []) + _leg_text(opt, f"Travel to {short}")
        same_day = v.arrive_day == v.leave
        if same_day:
            items += arrives + [check_in] + evenings
        leg_cost = group_cost(opt, travelers).mid if opt else 0
        add(v.leave, f"Travel to {short}", items, st.stay_pick if same_day else None,
            leg_cost + daily_food + (nightly if same_day and st.nights else 0))
        for i in range(v.leave + 1, v.until):
            if i < v.arrive_day:
                add(i, f"On the way to {short}", ["Still travelling"], None, daily_food)
                continue
            first_day = i == v.arrive_day
            if first_day and not early:
                add(i, f"Arrive in {short}", arrives + [check_in] + evenings, st.stay_pick, daily_food + daily_local + nightly)
                continue
            g = groups.pop(0) if groups else []
            if first_day and any(a.category == "trek" for a in g):  # not straight off the road
                groups.insert(0, g)
                g = []
            if len(g) == 1 and g[0].category == "trek":
                title = f"Trek day: {g[0].name}"
                its = [f"Full day: {g[0].name} (~{g[0].distance_km} km away in a straight line — trailhead may be a drive) "
                       "· start early, carry water & rain gear"]
            elif g:
                title = " · ".join(a.name for a in g[:2])
                its = [f"{a.name} ({a.category}, {a.distance_km} km)" for a in g]
            else:
                title, its = f"Free day in {short}", ["Explore markets, cafés and local food at your pace"]
            add(i, title, (arrives + [check_in] if first_day else []) + its, st.stay_pick, daily_food + daily_local + nightly)

    pick = legs[-1].pick if legs else None
    back = [f"Home about {timeline.clock(home[1])}"] if home else []
    same_day = home_day == home_leave
    add(home_leave, "Head home", ["Check out"] + _leg_text(pick, "Travel home") + (back if same_day else []), None,
        (group_cost(pick, travelers).mid if pick else 0) + daily_food)
    for i in range(home_leave + 1, home_day + 1):
        add(i, "Arrive home" if i == home_day else "On the way home", back if i == home_day else ["Still travelling"],
            None, daily_food)
    for i, leg in enumerate(legs):
        leg.date = date_for(visits[i].leave if i < len(visits) else home_leave)

    first = stops[0] if stops else None
    breakdown = {"Transport": transport, "Stay": stay_total, "Food": food, "Local travel & tickets": local}
    return TripPlan(
        request=req, destination=" → ".join(s.name.split(",")[0] for s in stops) if len(stops) > 1 else (first.name if first else ""),
        season=first.season if first else None,
        outbound=legs[0].options if legs else [], inbound=legs[-1].options if legs else [],
        activities=[a for s in stops for a in s.activities], stays=[x for s in stops for x in s.stays],
        insights=[i for s in stops for i in s.insights], days=days, total_cost=total, cost_breakdown=breakdown,
        warnings=warnings, stops=stops, legs=legs, group_trips=group_trips or [], origin_metro=origin_metro,
    )


async def plan_trip(req: TripRequest, emit: Emit, *, prev_results: dict[str, Any] | None = None, parent: str | None = None,
                    day_overrides: list | None = None, think=None, thread_id: str | None = None) -> tuple[TripPlan, dict[str, Any]]:
    """Plan a (multi-stop) trip with the LangGraph planning graph (backend/app/graph).

    Emits progress per step; one failing source never sinks the plan. `extras["results"]` carries the raw tool
    results so a refined plan can reuse them (`prev_results`)."""
    from backend.app.graph.graph import run_plan  # the graph imports this module's helpers

    return await run_plan(req, emit, prev_results=prev_results, parent=parent, day_overrides=day_overrides, think=think, thread_id=thread_id)


async def _group_trips(places: list[str], origin: str, month: int, budget_pp: int | None) -> list[GroupTrip]:
    batches = await asyncio.gather(*(research.group_trips(p, origin, month, budget_pp) for p in places))
    seen, out = set(), []
    for t in (t for b in batches for t in b):
        if t.operator not in seen:
            seen.add(t.operator)
            out.append(t)
    out.sort(key=lambda t: (t.fits_budget is not True, t.price_from_inr is None, t.price_from_inr or 0))
    return out[:10]


def _metro_msg(m: MetroInfo) -> str:
    if not m.has_metro:
        return f"No metro in {m.city}"
    return f"{m.city}: {', '.join(m.systems) or 'metro'}" + (f" · {len(m.lines)} lines" if m.lines else "")
