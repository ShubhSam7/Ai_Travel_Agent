"""Mappls (MapmyIndia) place search: the primary resolver for Indian place names when MAPPLS_API_KEY is set.

Geocode:     GET https://search.mappls.com/search/address/geocode?address=<q>&access_token=<key>
Autosuggest: GET https://search.mappls.com/search/places/autosuggest/json?query=<q>&access_token=<key>
             (query at most 45 characters, or Mappls answers 400)

The key travels in the query string, so calls are cached under our own keys (fetch_json would put the
params, key included, into the cache) and errors are logged with the key masked. No key, an error or an
empty answer all return None, so the geocoder falls back to Ola Maps / Open-Meteo / Geoapify.
"""

from __future__ import annotations

import logging
import re

from backend.app.config import get_settings

from .http import cache, fetch_json
from .ola import STATES

log = logging.getLogger("mappls")
BASE = "https://search.mappls.com"
TTL = 90 * 86_400
MAX_QUERY = 45
# Most specific first: the place a traveller names is usually a village or locality, not the district.
NAME_FIELDS = ("village", "subLocality", "locality", "city", "subDistrict", "district")


def _key() -> str | None:
    return get_settings().mappls_api_key


def clip(query: str, limit: int = MAX_QUERY) -> str:
    """Trim to Mappls's 45-character limit at a word or comma boundary (never mid-word)."""
    q = re.sub(r"\s+", " ", query).strip()
    if len(q) <= limit:
        return q
    cut = q[:limit]
    if q[limit] not in " ," and (" " in cut or "," in cut):  # the limit falls inside a word: drop that word
        cut = cut[: max(cut.rfind(" "), cut.rfind(","))]
    return cut.rstrip(" ,") or q[:limit]


async def _get(path: str, params: dict, ck: str) -> dict | None:
    if (hit := cache().get(ck)) is not None:
        return hit
    key = _key()
    if not key:
        return None
    try:
        data = await fetch_json(BASE + path, params={**params, "access_token": key}, ttl=0, retries=2, timeout=15)
    except RuntimeError as e:  # bad key, quota, 4xx/5xx, network
        log.warning("Mappls %s failed: %s", path, str(e).replace(key, "<key>"))
        return None
    cache().set(ck, data, TTL)
    return data


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _state_in(text: str | None) -> str | None:
    return next((s for s in sorted(STATES, key=len, reverse=True) if text and s.lower() in text.lower()), None)


async def geocode(address: str) -> list[dict]:
    """Candidates from Mappls geocode: [{names, lat, lon, state, address}] (best first)."""
    data = await _get("/search/address/geocode", {"address": address}, f"mappls:geocode:{address.lower().strip()}")
    res = (data or {}).get("copResults") or []
    out = []
    for r in (res if isinstance(res, list) else [res]):
        lat, lon = _num(r.get("latitude")), _num(r.get("longitude"))
        if lat is None or lon is None:
            continue
        names = [str(r[f]).strip() for f in NAME_FIELDS if r.get(f)]
        out.append({"names": names, "lat": lat, "lon": lon,
                    "state": _state_in(r.get("state")) or r.get("state") or _state_in(r.get("formattedAddress")),
                    "address": r.get("formattedAddress") or ", ".join(names)})
    return out


async def autosuggest(query: str) -> list[dict]:
    """Suggestions: [{names, lat, lon, state, address}]. Suggestions without coordinates are geocoded
    from their name and address (Mappls often returns only an eLoc)."""
    q = clip(query)
    data = await _get("/search/places/autosuggest/json", {"query": q}, f"mappls:suggest:{q.lower()}")
    out = []
    for s in (data or {}).get("suggestedLocations") or []:
        name, addr = (s.get("placeName") or "").strip(), (s.get("placeAddress") or "").strip()
        if not name:
            continue
        lat, lon = _num(s.get("latitude")), _num(s.get("longitude"))
        if lat is None or lon is None:
            found = await geocode(f"{name}, {addr}" if addr else name)
            if not found:
                continue
            lat, lon = found[0]["lat"], found[0]["lon"]
        out.append({"names": [name], "lat": lat, "lon": lon, "state": _state_in(addr), "address": addr})
    return out
