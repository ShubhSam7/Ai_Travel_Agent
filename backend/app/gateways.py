"""Gateway hubs: how people from a smaller town really travel far. When the direct train is missing, takes most of a
day or runs on few days, go to the nearest big city first (Lalitpur → Bhopal) and take the fast train or the flight
from there. Works in both directions: on the way home the hub comes last.

Hubs come from data/gateways.yaml. They are screened with the offline timetable; live RailRadar calls (a small
monthly quota) are spent only on the hub that passes, undated so the cache serves every travel date.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from mcp_servers.common import flights
from mcp_servers.common.geocode import Place, haversine_km
from mcp_servers.common.knowledge import load_yaml
from mcp_servers.rail import logic as rail_logic
from mcp_servers.rail import railradar
from mcp_servers.rail import server as rail

from . import planner
from .models import Leg, Mode, RouteOption

log = logging.getLogger("travel.gateways")
SLOW_MIN = 16 * 60     # a direct train this long is worth beating
FEW_DAYS = 3           # ...or one that runs on this many days a week or fewer
MIN_LEG_KM = 300       # shorter trips: the road is the answer
REACH_KM = (40, 250)   # how far from the small town a hub may be
CITY_KM = 30           # a place this close to a hub is the hub
MAX_DETOUR = 1.35
SAVES_MIN = 120        # worth suggesting only when it beats the direct train by this much


@dataclass(frozen=True)
class Gateway:
    city: str
    station: rail_logic.Station
    live: str              # station code today
    air: flights.Airport | None

    @property
    def place(self) -> Place:
        return Place(self.city, self.station.lat, self.station.lon, self.station.state, "IN")


def all_gateways() -> list[Gateway]:
    air = {a.code: a for a in flights.airports()}
    out = []
    for g in load_yaml("gateways.yaml"):
        st = rail.src().get(g["rail"][0])
        if st and st.lat is not None:
            out.append(Gateway(g["city"], st, g["rail"][1], air.get(g.get("air"))))
    return out


def nearest(p: Place, other: Place, limit: int = 2) -> list[Gateway]:
    """Hubs within reach of `p` that lie roughly on the way to `other`. Empty when `p` is a big city itself."""
    direct = haversine_km(p.lat, p.lon, other.lat, other.lon)
    found = []
    for g in all_gateways():
        d1 = haversine_km(p.lat, p.lon, g.station.lat, g.station.lon)
        if d1 < CITY_KM:
            return []
        d2 = haversine_km(g.station.lat, g.station.lon, other.lat, other.lon)
        if REACH_KM[0] <= d1 <= REACH_KM[1] and d2 > REACH_KM[0] and (d1 + d2) / direct <= MAX_DETOUR:
            found.append((d1 + d2, g))
    return [g for _, g in sorted(found, key=lambda x: x[0])[:limit]]


def around(p: Place, limit: int = 2) -> list[dict]:
    """Nearest hubs to a smaller town, for a hint before the destination is known."""
    km = sorted(((haversine_km(p.lat, p.lon, g.station.lat, g.station.lon), g) for g in all_gateways()), key=lambda x: x[0])
    if not km or km[0][0] < CITY_KM:
        return []
    return [{"city": g.city, "km": round(d * 1.25, -1), "air": bool(g.air)} for d, g in km if REACH_KM[0] <= d <= REACH_KM[1]][:limit]


def why_not_direct(a: str, b: str, minutes: list[int], days_a_week: list[int]) -> str | None:
    """The reason to look beyond the direct trains, in a traveller's words; None when they're fine."""
    if not minutes:
        return f"There's no direct train from {a} to {b}"
    if min(minutes) > SLOW_MIN:
        return f"The {'only' if len(minutes) == 1 else 'fastest'} direct train from {a} to {b} takes about {round(min(minutes) / 60)} h"
    if days_a_week and max(days_a_week) <= FEW_DAYS:
        n = max(days_a_week)
        return f"Direct trains from {a} to {b} run only {n} day{'s' * (n > 1)} a week"
    return None


async def _trains(a: list[rail_logic.Station], a_live: str, b: list[rail_logic.Station], b_live: str,
                  on: dt.date | None) -> list[dict]:
    """Direct trains between a town's stations and a hub, fastest first."""
    rows = rail.src().trains_between([s.code for s in a], [s.code for s in b], 30) if a and b else []
    if not rows:  # nothing in the offline timetable: not worth a live call
        return []
    if (live := await railradar.between(a_live, b_live)) is not None:
        rows = [t for t in live if not on or not t.get("board_days") or railradar.DAYS[on.weekday()] in t["board_days"]]
    return sorted(rows, key=lambda t: t["duration_min"])


def _hub_stations(g: Gateway) -> list[rail_logic.Station]:
    return [s for c in rail._city_codes(g.station) if (s := rail.src().get(c))]


async def _airport_leg(a: Place, b: Place, small_is_start: bool, g: Gateway, on: dt.date | None, travelers: int,
                       month: int | None = None) -> list[Leg]:
    """The flight between the hub and the far end, with the road at the far end. Tries the far end's nearest
    airports as well as its biggest: Pune's own, before Mumbai's and a 3 h bus."""
    far = b if small_is_start else a
    if not g.air:
        return []
    by_km = sorted(flights.airports(), key=lambda x: haversine_km(far.lat, far.lon, x.lat, x.lon))[:2]
    best = flights.best_airport(far)
    ends = {x.code: x for x in [*by_km, *([best[0]] if best else [])]
            if x.code != g.air.code and haversine_km(far.lat, far.lon, x.lat, x.lon) <= flights.SEARCH_KM}
    options = []
    for x in ends.values():
        o, d = (g.air, x) if small_is_start else (x, g.air)
        if haversine_km(o.lat, o.lon, d.lat, d.lon) < 400:
            continue
        fe = flights.between(o, d, on, travelers)
        fly = Leg(mode=Mode.flight, from_place=o.label, to_place=d.label, duration_min=fe.minutes, cost=fe.cost,
                  operator=f"Flight {o.code} → {d.code}" + (" (1 stop)" if fe.stops else ""),
                  booking_url=fe.booking_url, notes=fe.notes)
        try:
            road = await (planner._road_leg(x.place, far, month) if small_is_start else planner._road_leg(far, x.place, month))
        except planner.RoadClosed:
            continue
        options.append([leg for leg in ((fly, road) if small_is_start else (road, fly)) if leg])
    return min(options, key=lambda legs: sum(leg.duration_min or 0 for leg in legs), default=[])


def _hours(minutes: int) -> str:
    h = round(minutes / 30) / 2
    return f"{h:g} h" if h >= 1 else f"{minutes} min"


def _ride(leg: Leg) -> str:
    t = _hours(leg.duration_min or 0)
    return f"{'an' if t.startswith(('8', '11 ', '11.', '18')) else 'a'} {t} {leg.mode.value}"


def _land(air: Leg, place: Place, code_end: str) -> str:
    """"Pune", or "Khajuraho, then on by road to Lalitpur" when the town has no airport of its own."""
    city = code_end.split(" (")[0]
    return place.title if city.lower() == place.name.lower() else f"{city} and go on to {place.title} by road"


async def options(origin: str, origin_p: Place, dest: str, dest_p: Place, on: dt.date | None, travelers: int, why: str,
                  hub_option: Callable[[dict, str | None, str | None], Awaitable[RouteOption | None]],
                  month: int | None = None) -> list[RouteOption]:
    """Routes through the best gateway at each small end: a train change there, and a flight from (or to) it. Each carries
    `via` and a plain-words `note`. `hub_option` is the planner's builder for two trains with a change."""
    if haversine_km(origin_p.lat, origin_p.lon, dest_p.lat, dest_p.lon) < MIN_LEG_KM:
        return []
    a_name, b_name = origin_p.title, dest_p.title
    everything: list[RouteOption] = []
    for small, other, name, starts in ((origin_p, dest_p, origin, True), (dest_p, origin_p, dest, False)):
        far_name = dest if starts else origin
        hubs = nearest(small, other)
        if not hubs:
            continue
        near = [s for s in await rail._resolve(name) if (s.distance_km or 0) <= 25]
        far = await rail._resolve(far_name)
        for g in hubs:
            hub_st = _hub_stations(g)
            out: list[RouteOption] = []
            # town ↔ hub: the train when it isn't much slower than the road
            if starts:
                short = await _trains(near, near[0].code if near else "", hub_st, g.live, on)
                ends = small, g.place
            else:
                short = await _trains(hub_st, g.live, near, near[0].code if near else "", None)
                ends = g.place, small
            try:
                road = await planner._road_leg(*ends, month)
            except planner.RoadClosed:
                road = None
            hop = planner._leg(rail_logic.to_legs(rail.src(), short[:1])[0]) if short else None
            if hop and road and (hop.duration_min or 0) > (road.duration_min or 0) + 60:
                hop = None
            ground = hop or road
            if not ground:
                continue
            took = _ride(ground)

            # hub ↔ far end by train
            long = (await _trains(hub_st, g.live, far, far[0].code, None) if starts
                    else await _trains(far, far[0].code, hub_st, g.live, on)) if far else []
            if short and long:
                first, second = (short, long) if starts else (long, short)
                for v in rail.pair_trains(first, second, f"{g.station.name} ({g.station.code})", None, on)[:1]:
                    codes = [s[0].code if s else None for s in ((near, far) if starts else (far, near))]
                    if opt := await hub_option(v, *codes):
                        opt.note = (f"{why} — take {took} to {g.city}, then a direct train to {b_name} (about "
                                    f"{_hours(long[0]['duration_min'])})" if starts else
                                    f"{why} — take a direct train to {g.city} (about {_hours(long[0]['duration_min'])}), "
                                    f"then {took} to {b_name}")
                        out.append(opt)
            # hub ↔ far end by air
            if air := await _airport_leg(origin_p, dest_p, starts, g, on, travelers, month):
                legs = [ground, *air] if starts else [*air, ground]
                far_road = air[0] if not starts and air[0].mode is not Mode.flight else None
                first = (f"take {_ride(far_road)} to {air[1].from_place.split(' (')[0]}, "
                         if far_road and (far_road.duration_min or 0) > 90 else "")
                out.append(RouteOption(label="flight", legs=legs, note=(
                    f"{why} — take {took} to {g.city}, then fly to {_land(air[0], dest_p, air[0].to_place)}" if starts
                    else f"{why} — {first}fly to {g.city}, then take {took} to {b_name}")))
            if out:
                for o in out:
                    o.via = g.city
                    o.note += f". About {_hours(planner.total_minutes(o))} in all" + (
                        "; leave 2-3 h between the two." if o.label == "flight" else ", with the wait.")
                log.info("gateway %s → %s via %s: %d option(s)", a_name, b_name, g.city, len(out))
                everything += out
                break  # the first hub that works at this end; the other end gets its own try
    return everything
