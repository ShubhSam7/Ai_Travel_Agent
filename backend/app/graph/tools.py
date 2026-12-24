"""The agents' tools: one typed front door onto the integrations the planner already uses.

Every tool is async, takes plain arguments (place names, months, dates as ISO strings), never raises, and returns
a JSON-ready dict: {"ok": True, ...} or {"ok": False, "error": "..."}. The planning graph's research Steps keep
calling the underlying functions directly (their cache keys drive reuse on refine), and the subagents and the chat
use these wrappers when they need to look something up themselves.
"""

from __future__ import annotations

import datetime as dt
import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from backend.app import places, planner
from mcp_servers.common import flights
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo
from mcp_servers.rail import server as rail
from mcp_servers.research import logic as research
from mcp_servers.stays import logic as stays
from mcp_servers.weather import logic as weather

log = logging.getLogger("travel.tools")


def _plain(v: Any) -> Any:
    """Pydantic models and dataclasses → JSON-ready dicts, recursively."""
    if isinstance(v, BaseModel):
        return v.model_dump(mode="json")
    if hasattr(v, "__dataclass_fields__"):
        return {k: _plain(getattr(v, k)) for k in v.__dataclass_fields__}
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    if isinstance(v, dt.date):
        return v.isoformat()
    return v


def tool(fn: Callable[..., Awaitable[dict[str, Any]]]) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Never raise: an agent should read a failure and plan around it."""

    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return {"ok": True, **_plain(await fn(*args, **kwargs))}
        except Exception as e:  # noqa: BLE001 — a tool failure is data for the agent
            log.warning("tool %s failed: %s", fn.__name__, e)
            return {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}

    return wrapper


async def _place(name: str) -> Place:
    found, _ = await places.resolve(name)
    return found


def _date(on: str | None) -> dt.date | None:
    return dt.date.fromisoformat(on) if on else None


def _month(on: str | None) -> int:
    """The travel month; about a month from now when no date is given, as in the planner."""
    return (_date(on) or dt.date.today() + dt.timedelta(days=30)).month


@tool
async def resolve_indian_place(name: str, context: list[str] | None = None) -> dict[str, Any]:
    """Place a name (any spelling, Hindi or Hinglish) on the map; `context` = the other stops of the trip."""
    found, query = await places.resolve(name, context)
    return {"place": found, "label": found.label, "matched": query}


@tool
async def get_season_and_weather(place: str, month: int, interests: list[str] | None = None) -> dict[str, Any]:
    """0-10 season verdict for a month: curated regional rules (closures, monsoon) + 5-year climate normals."""
    p = await _place(place)
    try:
        normals = await weather.month_normals(p, month)
    except Exception:  # noqa: BLE001 — the curated rules still give a verdict
        normals = None
    return {"place": p.label, "verdict": weather.score_season(p, month, normals, interests or []), "normals": normals}


@tool
async def search_trains_and_transit(origin: str, destination: str, travelers: int = 1, on: str | None = None) -> dict[str, Any]:
    """Cheapest / Fastest / Comfort ways between two places: trains (live, with hub changes), buses, cabs, flights."""
    a, b = await _place(origin), await _place(destination)
    options = await planner.transport_options(origin, a, destination, b, travelers, on=_date(on), month=_month(on))
    return {"from": a.label, "to": b.label, "options": options}


@tool
async def trains_between(origin: str, destination: str, limit: int = 8) -> dict[str, Any]:
    """Direct trains with class-wise fares between two cities (stations resolved from names)."""
    return await rail.trains_between(origin, destination, limit=limit)


@tool
async def get_road_leg(origin: str, destination: str, on: str | None = None) -> dict[str, Any]:
    """Driving distance and time, with cab and bus cost bands (Ola Maps, else OSRM). Give the travel date `on`: a road over
    a mountain pass shut then is replaced by the open way round, or `closed` names the pass and there is no road."""
    a, b = await _place(origin), await _place(destination)
    return {"from": a.label, "to": b.label, **await geo.road_route(a, b, month=_month(on))}


@tool
async def estimate_flight_option(origin: str, destination: str, travelers: int = 1, on: str | None = None) -> dict[str, Any]:
    """A flight between the nearest airports, or none when flying makes no sense (short leg, no airport)."""
    a, b = await _place(origin), await _place(destination)
    return {"flight": flights.estimate(a, b, _date(on), travelers)}


@tool
async def search_places_and_activities(place: str, interests: list[str] | None = None, radius_km: float = 25,
                                       limit: int = 20) -> dict[str, Any]:
    """Sights and activities near a place per interest (OSM, Wikipedia, Geoapify, curated signature activities)."""
    p = await _place(place)
    return {"place": p.label, "activities": await geo.nearby_attractions(p, radius_km, interests or ["sightseeing"], limit)}


@tool
async def search_stays_raw(place: str, kinds: list[str] | None = None, radius_km: float = 5, limit: int = 12) -> dict[str, Any]:
    """Raw places to stay near a place (unfiltered: the Stays agent curates them)."""
    p = await _place(place)
    return {"place": p.label, "stays": await stays.find_stays(p, radius_km, kinds, False, limit)}


@tool
async def search_reddit_insights(place: str, limit: int = 6) -> dict[str, Any]:
    """Traveller tips and warnings from Reddit threads and search excerpts."""
    return {"place": place, "insights": await research.reddit_insights(place, limit)}


TOOLS: dict[str, Callable[..., Awaitable[dict[str, Any]]]] = {
    f.__name__: f for f in (resolve_indian_place, get_season_and_weather, search_trains_and_transit, trains_between,
                            get_road_leg, estimate_flight_option, search_places_and_activities, search_stays_raw,
                            search_reddit_insights)
}
