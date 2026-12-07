"""rail-mcp: Indian Railways stations and direct trains between cities, with class-wise fare estimates.

Data: datameet/railways open dataset (2016 snapshot) — results say so; verify on IRCTC.
Build the db first:  uv run python scripts/load_rail.py
Run:                 uv run python -m mcp_servers.rail.server
"""

from __future__ import annotations

from functools import lru_cache

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.geocode import geocode, haversine_km

from . import logic

mcp = MCPServer("rail", instructions="Indian Railways: find stations, direct trains between cities, fare estimates by class. Timetable is a 2016 open-data snapshot; always tell the user to verify on IRCTC.")


@lru_cache
def src() -> logic.RailSource:
    return logic.RailSource()


async def _resolve(place_or_code: str, radius_km: float = 25) -> list[logic.Station]:
    if logic.looks_like_code(place_or_code) and (s := src().get(place_or_code)):
        return [s]
    p = await geocode(place_or_code)
    near = src().near(p, radius_km)
    if not near:  # small towns: widen the net to the nearest railhead
        near = src().near(p, 80, limit=4)
    return near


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
async def trains_between(origin: str, destination: str, classes: list[str] | None = None, limit: int = 12) -> dict:
    """Direct trains from origin to destination (city names or station codes). Covers all major stations
    of a city (e.g. Delhi → NDLS, NZM, DLI, ANVT). Returns departure, duration, classes and INR fare bands
    per class (2S, SL, CC, 3E, 3A, 2A, 1A). If there is no direct train, `via_railheads` lists the nearest major junctions with trains plus the road distance onward."""
    a, b = await _resolve(origin), await _resolve(destination)
    trains = src().trains_between([s.code for s in a], [s.code for s in b], min(limit, 30))
    result = {
        "origin_stations": [f"{s.name} ({s.code})" for s in a],
        "destination_stations": [f"{s.name} ({s.code})" for s in b],
        "data_as_of": src().meta.get("data_as_of"),
        "trains": logic.to_legs(src(), trains, classes),
        "book": logic.IRCTC_URL,
    }
    if not trains and not logic.looks_like_code(destination):
        result["via_railheads"] = await _via_railheads(a, destination, classes)
    return result


async def _via_railheads(origin_stations: list[logic.Station], destination: str, classes: list[str] | None) -> list[dict]:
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
