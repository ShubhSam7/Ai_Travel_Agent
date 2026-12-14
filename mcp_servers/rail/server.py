"""rail-mcp: Indian Railways stations and direct trains between cities, with class-wise fare estimates.

Data: RailRadar live timetable (RAILRADAR_API_KEY), else datameet/railways open dataset (2016 snapshot).
Build the db first:  uv run python scripts/load_rail.py
Run:                 uv run python -m mcp_servers.rail.server
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.geocode import geocode, haversine_km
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
                    if name.lower() in (query, p.name.lower())), [])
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
    return result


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
