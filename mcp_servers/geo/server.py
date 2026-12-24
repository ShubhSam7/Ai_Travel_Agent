"""geo-mcp: locate places, road routes with cab/bus costs, nearby attractions, destination guides.

Run: uv run python -m mcp_servers.geo.server
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.geocode import geocode

from . import logic

mcp = MCPServer("geo", instructions="Indian places: geocoding, road routes with cab/bus fares, attractions by interest, Wikivoyage guides.")


@mcp.tool()
async def locate(place: str) -> dict:
    """Latitude/longitude and state of a place. Use "Place, State" to disambiguate."""
    p = await geocode(place)
    return {"name": p.name, "state": p.state, "lat": p.lat, "lon": p.lon}


@mcp.tool()
async def road_route(origin: str, destination: str, month: int | None = None) -> dict:
    """Driving distance and time between two places, with cab (hatchback/sedan/SUV) and bus
    (state ordinary / AC sleeper) cost bands in INR and redBus links. Give the travel month (1-12): roads over
    mountain passes shut then are replaced by the open way round, or `closed` names the pass and there are no options."""
    return await logic.road_route(await geocode(origin), await geocode(destination), month)


@mcp.tool()
async def nearby_attractions(place: str, radius_km: float = 30, interests: list[str] | None = None, limit: int = 25) -> dict:
    """Named attractions near a place from OpenStreetMap. interests: sightseeing, culture, trekking,
    nature, water, beach, adventure, food (aliases like "rafting" or "hiking" work). Notable places first."""
    p = await geocode(place)
    acts = await logic.nearby_attractions(p, min(radius_km, 80), interests or [], limit)
    return {"place": p.label, "radius_km": radius_km, "attractions": [a.model_dump(exclude_none=True) for a in acts],
            "source": "OpenStreetMap contributors (ODbL)"}


@mcp.tool()
async def metro(place: str) -> dict:
    """Whether a city has a metro / urban rail, with system names, lines and number of stations nearby."""
    return (await logic.metro_info(await geocode(place))).model_dump()


@mcp.tool()
async def destination_guide(place: str) -> dict:
    """Wikivoyage travel guide sections (Understand, Get in, See, Do, Eat, Sleep, Stay safe...) for a destination."""
    return await logic.destination_guide(place.split(",")[0].strip())


if __name__ == "__main__":
    mcp.run()
