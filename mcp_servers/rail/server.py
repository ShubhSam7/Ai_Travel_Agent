"""rail-mcp: Indian Railways stations and direct trains between cities, with class-wise fare estimates.

Data: RailRadar live timetable (RAILRADAR_API_KEY), else datameet/railways open dataset (2016 snapshot).
Build the db first:  uv run python scripts/load_rail.py
Run:                 uv run python -m mcp_servers.rail.server
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.geocode import Place, geocode, haversine_km
from mcp_servers.common.knowledge import load_yaml

from . import logic, railradar

mcp = MCPServer("rail", instructions="Indian Railways: find stations, direct trains between cities, fare estimates by class. Timetable is a 2016 open-data snapshot; always tell the user to verify on IRCTC.")


@lru_cache
def src() -> logic.RailSource:
    return logic.RailSource()


def _with_distance(s: logic.Station, p) -> logic.Station:
    return logic.Station(**{**vars(s), "distance_km": round(haversine_km(p.lat, p.lon, s.lat, s.lon), 1)})


async def _resolve(place_or_code: str, radius_km: float = 25) -> list[logic.Station]:
    """Stations for a place, the one to search from first: the curated railhead for hill towns
    (Dharamshala → Pathankot), else the busiest nearby station. When only toy-train or passenger halts are
    near (under 15 trains a day), the two nearest big junctions within 150 km go first."""
    if logic.looks_like_code(place_or_code) and (s := src().get(place_or_code)):
        return [s]
    p = await geocode(place_or_code)
    query = place_or_code.split(",")[0].strip().lower()
    curated = next((codes for name, codes in load_yaml("seasons.yaml").get("railheads", {}).items()
                    if name.lower() in (query, p.name.lower(), (p.region or "").lower())), [])
    heads = [_with_distance(s, p) for c in curated if (s := src().get(c)) and s.lat is not None]
    near = src().near(p, radius_km)
    if not heads and max((s.halting_trains for s in near), default=0) < 15:
        hubs = sorted(src().near(p, 150, limit=40, min_trains=25), key=lambda h: h.distance_km or 0)
        for h in hubs:
            if len(heads) < 2 and all(haversine_km(h.lat, h.lon, x.lat, x.lon) >= 40 for x in heads):
                heads.append(h)
    codes = {s.code for s in heads}
    return heads + [s for s in near if s.code not in codes]


def _st(s: logic.Station) -> dict:
    return {k: v for k, v in vars(s).items() if v is not None}


@mcp.tool()
def search_stations(query: str, limit: int = 10) -> dict:
    """Find stations by name prefix or code (e.g. "Dehradun", "NDLS"). Busiest first."""
    return {"stations": [_st(s) for s in src().search(query, limit)]}


@mcp.tool()
async def stations_near(place: str, radius_km: float = 25) -> dict:
    """Railway stations near a place, busiest first — use to find the nearest railhead for hill towns."""
    p = await geocode(place)
    return {"place": p.label, "stations": [_st(s) for s in src().near(p, min(radius_km, 150), limit=10, min_trains=1)]}


@mcp.tool()
async def trains_between(origin: str, destination: str, classes: list[str] | None = None, limit: int = 12,
                         date: str | None = None) -> dict:
    """Direct trains from origin to destination (city names or station codes). Covers all major stations
    of a city (e.g. Delhi → NDLS, NZM, DLI, ANVT). Returns departure, duration, classes and INR fare bands
    per class (2S, SL, CC, 3E, 3A, 2A, 1A). `date` (YYYY-MM-DD) keeps only trains running that day.
    Uses RailRadar's live timetable when RAILRADAR_API_KEY is set, else the 2016 open-data snapshot.
    If there is no direct train, `via_railheads` lists the nearest major junctions with trains plus the road distance onward."""
    on = dt.date.fromisoformat(date) if date else None
    a, b = await _resolve(origin), await _resolve(destination)
    live = await railradar.between(a[0].code, b[0].code, on) if a and b else None
    trains = live[:limit] if live is not None else src().trains_between([s.code for s in a], [s.code for s in b], min(limit, 30))
    result = {
        "origin_stations": [f"{s.name} ({s.code})" for s in a],
        "destination_stations": [f"{s.name} ({s.code})" for s in b],
        "data_as_of": "live (RailRadar)" if live is not None else src().meta.get("data_as_of"),
        "trains": logic.to_legs(src(), trains, classes),
        "book": logic.IRCTC_URL,
    }
    if not trains and not logic.looks_like_code(destination):
        result["via_railheads"] = await _via_railheads(a, destination, classes, on)
    if not trains and a and b and not any(v["trains"] for v in result.get("via_railheads") or []):
        result["via_hubs"] = await _via_hubs(a, b, classes, on)
    return result


# Big junctions where long-distance trains meet: (code in the 2016 list, code today) when renamed.
HUBS: list[tuple[str, str]] = [
    ("NDLS", "NDLS"), ("CNB", "CNB"), ("LKO", "LKO"), ("ALD", "PRYJ"), ("MGS", "DDU"), ("BSB", "BSB"),
    ("PNBE", "PNBE"), ("ASN", "ASN"), ("HWH", "HWH"), ("NJP", "NJP"), ("GHY", "GHY"), ("JHS", "JHS"),
    ("BPL", "BPL"), ("ET", "ET"), ("NGP", "NGP"), ("KOTA", "KOTA"), ("JP", "JP"), ("UMB", "UMB"),
    ("ADI", "ADI"), ("CSTM", "CSMT"), ("PUNE", "PUNE"), ("SC", "SC"), ("BZA", "BZA"), ("SBC", "SBC"),
    ("MAS", "MAS"), ("BBS", "BBS"), ("R", "R"),
]
WAIT_OK = (120, 360)       # a comfortable change: 2-6 h
WAIT_MAX = (60, 720)       # accepted when nothing fits the comfortable window, flagged as a long wait


def _city_codes(s: logic.Station) -> list[str]:
    """The station and its neighbours within 15 km (a city's other terminals) in the 2016 list."""
    return [x.code for x in src().near(Place(s.name, s.lat, s.lon, s.state, "IN"), 15, limit=6)] or [s.code]


async def _hub_trains(from_st: logic.Station, from_live: str, to_st: logic.Station, to_live: str,
                      on: dt.date | None) -> list[dict]:
    """Direct trains between two stations' cities: live when RailRadar answers, else the 2016 snapshot."""
    live = await railradar.between(from_live, to_live, on)
    if live is not None:
        return live
    return src().trains_between(_city_codes(from_st), _city_codes(to_st), 15)


def pair_trains(first: list[dict], second: list[dict], hub: str, classes: list[str] | None, on: dt.date | None) -> list[dict]:
    """Up to three train pairs that connect at `hub`, quickest first: a comfortable wait when there is one, else a long one."""
    for lo, hi in (WAIT_OK, WAIT_MAX):
        pairs = []
        for t1 in first[:8]:
            arrive = t1["dep"] + t1["duration_min"]  # minutes after midnight of the boarding day
            for t2 in second[:12]:
                wait = (t2["dep"] - arrive) % 1440
                if not lo <= wait <= hi:
                    continue
                if on and t2.get("board_days"):
                    leaves = on + dt.timedelta(days=(arrive + wait) // 1440)
                    if railradar.DAYS[leaves.weekday()] not in t2["board_days"]:
                        continue
                pairs.append((t1["duration_min"] + wait + t2["duration_min"], wait, t1, t2))
        if pairs:
            pairs.sort(key=lambda p: p[0])
            out, seen = [], set()
            for total, wait, t1, t2 in pairs:
                if (t1["num"], t2["num"]) in seen:
                    continue
                seen.add((t1["num"], t2["num"]))
                out.append({"hub": hub, "wait_min": wait, "long_wait": lo == WAIT_MAX[0],
                            "total_min": total, "trains": logic.to_legs(src(), [t1, t2], classes)})
                if len(out) == 3:
                    break
            return out
    return []


async def _via_hubs(origin_stations: list[logic.Station], dest_stations: list[logic.Station],
                    classes: list[str] | None, on: dt.date | None, max_hubs: int = 2) -> list[dict]:
    """No direct train (e.g. Lalitpur → Kaziranga): two trains with one change at a big junction that
    lies roughly on the way (at most 35% longer than the straight line), with a 2-6 h wait (up to 12 h
    if nothing fits, flagged). Tries the best-placed hubs in turn and stops at the first that works."""
    a, b = origin_stations[0], dest_stations[0]
    if a.lat is None or b.lat is None:
        return []
    direct = haversine_km(a.lat, a.lon, b.lat, b.lon)
    if direct < 250:
        return []  # short hops: road is the answer
    ends = {s.code for s in origin_stations + dest_stations}
    a_codes, b_codes = [s.code for s in origin_stations], [s.code for s in dest_stations]
    ranked = []
    for old, live in HUBS:
        h = src().get(old)
        if not h or h.lat is None or old in ends:
            continue
        d1, d2 = haversine_km(a.lat, a.lon, h.lat, h.lon), haversine_km(h.lat, h.lon, b.lat, b.lon)
        detour = (d1 + d2) / direct
        if d1 < 60 or d2 < 60 or detour > 1.35:
            continue
        # Screen with the free offline timetable: the hub needs trains from our start AND on to the
        # destination. Live RailRadar calls are spent only on the hubs that pass.
        hub_city = _city_codes(h)
        n1 = len(src().trains_between(a_codes, hub_city, 30))
        n2 = len(src().trains_between(hub_city, b_codes, 30))
        if n1 and n2:
            ranked.append((round(detour, 1), -min(n1, n2), h, live))
    ranked.sort(key=lambda r: (r[0], r[1]))  # most direct first, then the best-connected

    for *_, hub, hub_live in ranked[:max_hubs]:
        first = await _hub_trains(a, a.code, hub, hub_live, on)
        if not first:
            continue
        second = await _hub_trains(hub, hub_live, b, b.code, None)  # its date depends on the first train
        if not second:
            continue
        if out := pair_trains(first, second, f"{hub.name} ({hub.code})", classes, on):
            return out
    return []


async def _via_railheads(origin_stations: list[logic.Station], destination: str, classes: list[str] | None,
                         on: dt.date | None = None) -> list[dict]:
    """No direct train (e.g. Manali): try major junctions within 300 km, then road for the last stretch."""
    dest = await geocode(destination)
    hubs = src().near(dest, 300, limit=80, min_trains=25)  # take all hubs, then nearest first
    hubs.sort(key=lambda h: h.distance_km or 0)
    options = []
    chosen: list[logic.Station] = []
    for hub in hubs:
        # Spread options out: skip junctions within 40 km of one already offered (same line, same road).
        if any(haversine_km(hub.lat, hub.lon, c.lat, c.lon) < 40 for c in chosen):
            continue
        trains = src().trains_between([s.code for s in origin_stations], [hub.code], 3)
        if trains and len(options) < 2:  # the two options the planner shows: confirm with the live timetable
            live = await railradar.between(origin_stations[0].code, hub.code, on)
            if live is not None:
                trains = live[:3]  # [] → no current direct train to this hub: skip it
        if trains:
            chosen.append(hub)
            road_km = round(haversine_km(hub.lat, hub.lon, dest.lat, dest.lon) * 1.4)
            options.append({
                "railhead": f"{hub.name} ({hub.code})",
                "road_km_to_destination": road_km,
                "last_mile": "bus or cab — use geo.road_route for fares",
                "trains": logic.to_legs(src(), trains, classes),
            })
        if len(options) == 4:
            break
    return options


if __name__ == "__main__":
    mcp.run()
