"""Shared India-aware geocoder (Open-Meteo geocoding, free, no key)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from . import ola
from .http import fetch_json
from .knowledge import load_yaml

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


@dataclass
class Place:
    name: str
    lat: float
    lon: float
    state: str | None
    country_code: str | None

    @property
    def label(self) -> str:
        return f"{self.name}, {self.state}" if self.state else self.name


async def geocode(name: str, country_code: str | None = "IN") -> Place:
    """Resolve a place name. Accepts "Place, State" hints; prefers curated known places,
    then the hinted/known state, then exact name, then the most populous match."""
    seasons = load_yaml("seasons.yaml")
    query, _, hint = (part.strip() for part in name.partition(","))
    anchors = seasons.get("state_anchors", {})
    if query in anchors:  # "Goa" -> search "Panjim" inside Goa
        query, hint = anchors[query], hint or query
    for alias, (lat, lon, state) in seasons.get("place_coords", {}).items():
        if alias.lower() == query.lower() and (not hint or hint.lower() == state.lower()):
            return Place(alias, lat, lon, state, "IN")
    hint = hint or seasons.get("known_places", {}).get(query, "")

    params: dict[str, Any] = {"name": query, "count": 10, "language": "en", "format": "json"}
    if country_code:
        params["countryCode"] = country_code
    results = (await fetch_json(GEOCODE_URL, params=params, ttl=30 * 86_400)).get("results") or []
    if not results and country_code == "IN" and (o := await ola.find_place(name)):
        return Place(o["name"], o["lat"], o["lon"], o["state"], "IN")  # small places Open-Meteo doesn't know
    if not results and country_code:
        return await geocode(name, None)
    if not results:
        raise ValueError(f"Could not find a place called {name!r}")

    def rank(x: dict) -> tuple:
        state_match = bool(hint) and (x.get("admin1") or "").lower() == hint.lower()
        exact = x.get("name", "").lower() == query.lower()
        return (state_match, exact, x.get("population") or 0)

    top = max(results, key=rank)
    return Place(top["name"], top["latitude"], top["longitude"], top.get("admin1"), top.get("country_code"))


async def candidate_states(name: str) -> list[str]:
    """States that have a place with exactly this name, when the name alone is ambiguous ("Lalitpur", "Aurangabad").
    Empty when there is a state hint, a curated known place, or only one match."""
    seasons = load_yaml("seasons.yaml")
    query, _, hint = (part.strip() for part in name.partition(","))
    if hint or any(query in seasons.get(k, {}) for k in ("state_anchors", "known_places", "place_coords")):
        return []
    params = {"name": query, "count": 10, "language": "en", "format": "json", "countryCode": "IN"}
    results = (await fetch_json(GEOCODE_URL, params=params, ttl=30 * 86_400)).get("results") or []
    exact = [x for x in results if x.get("name", "").lower() == query.lower() and x.get("admin1")]
    pop: dict[str, int] = {}
    for x in exact:
        pop[x["admin1"]] = max(pop.get(x["admin1"], 0), x.get("population") or 0)
    ranked = sorted(pop, key=lambda s: -pop[s])
    # Only ask when the runner-up is a real contender (a hamlet with the same name as a famous town isn't).
    if len(ranked) < 2 or not pop[ranked[0]] or pop[ranked[1]] < 0.2 * pop[ranked[0]]:
        return []
    return [s for s in ranked if pop[s] >= 0.2 * pop[ranked[0]]][:4]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
