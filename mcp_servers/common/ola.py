"""Ola Maps (https://maps.olakrutrim.com): India-first road routing and geocoding.

Used for driving distance/time (traffic-aware, knows Indian hill roads), falling back to the public
OSRM server, and as a geocoder for small places Open-Meteo doesn't know. Free: 100,000 calls a month per
API, 2,000 a minute. The key goes in the `api_key` query parameter, so these calls keep their own cache
keys (fetch_json would put the params, key included, into data/cache.db).
"""

from __future__ import annotations

import logging
import uuid

from backend.app.config import get_settings

from .http import fetch_json, cache

log = logging.getLogger("ola")
BASE = "https://api.olamaps.io"
TTL = 30 * 86_400


async def _call(method: str, path: str, params: dict, ck: str, ttl: float = TTL) -> dict | None:
    """Cached Ola call; None when there's no key or Ola fails (callers fall back)."""
    if (hit := cache().get(ck)) is not None:
        return hit
    key = get_settings().ola_maps_api_key
    if not key:
        return None
    try:
        data = await fetch_json(BASE + path, method=method, params={**params, "api_key": key},
                                headers={"X-Request-Id": str(uuid.uuid4())}, ttl=0, retries=2, timeout=20)
    except RuntimeError as e:  # PermanentError (bad key, domain not allowed, quota) or network
        log.warning("Ola %s failed: %s", path, str(e).replace(key, "<key>"))
        return None
    cache().set(ck, data, ttl)
    return data


async def drive(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float] | None:
    """(km, minutes) by road, or None."""
    a, b = f"{lat1:.5f},{lon1:.5f}", f"{lat2:.5f},{lon2:.5f}"
    data = await _call("POST", "/routing/v1/directions",
                       {"origin": a, "destination": b, "overview": "false", "steps": "false"},
                       f"ola:drive:{a}:{b}")
    try:
        leg = data["routes"][0]["legs"][0]
        return leg["distance"] / 1000, leg["duration"] / 60
    except (TypeError, KeyError, IndexError):
        return None


def _decode(line: str) -> list[tuple[float, float]]:
    """(lat, lon) points of an encoded polyline."""
    out, i, at = [], 0, [0, 0]
    while i < len(line):
        for axis in (0, 1):
            value = shift = 0
            while True:
                bits = ord(line[i]) - 63
                i += 1
                value |= (bits & 31) << shift
                shift += 5
                if bits < 32:
                    break
            at[axis] += ~(value >> 1) if value & 1 else value >> 1
        out.append((at[0] / 1e5, at[1] / 1e5))
    return out


async def drive_line(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float, list[tuple[float, float]]] | None:
    """(km, minutes, points) by road, or None. The points say which mountain passes the road goes over."""
    a, b = f"{lat1:.5f},{lon1:.5f}", f"{lat2:.5f},{lon2:.5f}"
    data = await _call("POST", "/routing/v1/directions",
                       {"origin": a, "destination": b, "overview": "full", "steps": "false"},
                       f"ola:line:{a}:{b}")
    try:
        route = data["routes"][0]
        leg = route["legs"][0]
        return leg["distance"] / 1000, leg["duration"] / 60, _decode(route.get("overview_polyline") or "")
    except (TypeError, KeyError, IndexError):
        return None


async def geocode(query: str) -> dict | None:
    """{name, lat, lon, state} for the best match in India, or None."""
    data = await _call("GET", "/places/v1/geocode", {"address": query, "language": "English"},
                       f"ola:geocode:{query.lower().strip()}")
    results = (data or {}).get("geocodingResults") or []
    # Towns and villages only: for unknown names Ola's top hits are often postcodes or shops elsewhere.
    places = [r for r in results if set(r.get("types") or []) & {"locality", "sublocality", "village"}]
    if not places:
        return None
    top = places[0]
    state = next((c.get("long_name") for c in top.get("address_components") or []
                  if "administrative_area_level_1" in (c.get("types") or [])), None)
    loc = top["geometry"]["location"]
    return {"name": top.get("name") or query, "lat": loc["lat"], "lon": loc["lng"], "state": state}


async def reverse(lat: float, lon: float) -> dict | None:
    """{name, state} of the town at a point. Rounded to ~1 km first: a town is all we need to know."""
    at = f"{lat:.2f},{lon:.2f}"
    data = await _call("GET", "/places/v1/reverse-geocode", {"latlng": at, "language": "en"}, f"ola:reverse:{at}")
    for r in (data or {}).get("results") or []:
        part = {t: c.get("long_name") for c in r.get("address_components") or [] for t in c.get("types") or []}
        town = part.get("locality") or part.get("administrative_area_level_3") or part.get("administrative_area_level_2")
        if town and part.get("administrative_area_level_1"):
            return {"name": town, "state": part["administrative_area_level_1"]}
    return None


STATES = {
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
    "Uttar Pradesh", "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands", "Chandigarh", "Delhi",
    "Dadra and Nagar Haveli and Daman and Diu", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
}
# What a traveller can mean by a place name; shops, hotels and schools named after a place are not it.
PLACE_TYPES = {"locality", "sublocality", "village", "street_address", "natural_feature", "tourist_attraction",
               "park", "administrative_area_level_3", "colloquial_area"}


async def autocomplete(query: str) -> list[dict]:
    """Ola's search-as-you-type matches ({name, lat, lon, state, types}), ranked by popularity. Finds
    spellings the geocoders miss (Cherrapunji, Mawlynnong) and is what "did you mean" suggestions use."""
    data = await _call("GET", "/places/v1/autocomplete", {"input": query},
                       f"ola:autocomplete:{query.lower().strip()}", ttl=7 * 86_400)
    out = []
    for p in (data or {}).get("predictions") or []:
        loc = (p.get("geometry") or {}).get("location") or {}
        if "lat" not in loc:
            continue
        terms = [t.get("value", "") for t in p.get("terms") or []]
        out.append({"name": (p.get("structured_formatting") or {}).get("main_text") or terms[0] if terms else query,
                    "lat": loc["lat"], "lon": loc["lng"], "types": p.get("types") or [],
                    "state": next((t for t in terms if t in STATES), None)})
    return out


async def find_place(query: str) -> dict | None:
    """Best match for a place name a traveller typed: a town/village from Ola's geocoder, else an
    autocomplete match with the same name (any place-like type) in India."""
    if hit := await geocode(query):
        return hit
    q = query.split(",")[0].strip().lower()
    for p in await autocomplete(query):
        if p["state"] and p["name"].lower() == q and set(p["types"]) & PLACE_TYPES:
            return {"name": p["name"], "lat": p["lat"], "lon": p["lon"], "state": p["state"]}
    return None


async def suggestions(query: str, limit: int = 4) -> list[str]:
    """ "Name, State" labels for "did you mean…" when a place can't be found."""
    out: list[str] = []
    for p in await autocomplete(query):
        if p["state"] and set(p["types"]) & PLACE_TYPES and (label := f"{p['name']}, {p['state']}") not in out:
            out.append(label)
    return out[:limit]
