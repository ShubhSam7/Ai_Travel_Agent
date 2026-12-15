"""Mappls (MapmyIndia) place search: the primary resolver for Indian place names when MAPPLS_API_KEY is set.

Geocode:     GET https://search.mappls.com/search/address/geocode?address=<q>&access_token=<key>
Text search: GET https://search.mappls.com/search/places/textsearch/json?query=<q>&access_token=<key>
Autosuggest: GET https://search.mappls.com/search/places/autosuggest/json?query=<q>&access_token=<key>
             (queries at most 45 characters, or Mappls answers 400)

With a static access_token these return the place's name, village/district/state, full address and eLoc,
but no coordinates (place-detail endpoints aren't open to this key). So Mappls *identifies* the place and
the geocoder takes coordinates for that exact address from Ola / Open-Meteo, checking the state agrees.
If a response does carry latitude/longitude, they are used directly.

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


def _cand(names: list[str], lat, lon, state: str | None, address: str, eloc: str | None) -> dict:
    return {"names": names, "lat": _num(lat), "lon": _num(lon), "state": state, "address": address, "eloc": eloc}


async def geocode(address: str) -> list[dict]:
    """Candidates from Mappls geocode, best first: [{names, lat, lon, state, address, eloc}].
    names: most specific first (village, locality, ... district); lat/lon are None when Mappls omits them."""
    data = await _get("/search/address/geocode", {"address": clip(address, 120)}, f"mappls:geocode:{address.lower().strip()}")
    res = (data or {}).get("copResults") or []
    out = []
    for r in (res if isinstance(res, list) else [res]):
        names = [str(r[f]).strip() for f in NAME_FIELDS if r.get(f)]
        if not names:
            continue
        state = _state_in(r.get("state")) or r.get("state") or _state_in(r.get("formattedAddress"))
        out.append(_cand(names, r.get("latitude"), r.get("longitude"), state,
                         r.get("formattedAddress") or ", ".join(names), r.get("eLoc")))
    return out


def _suggestions(data: dict | None) -> list[dict]:
    out = []
    for s in (data or {}).get("suggestedLocations") or []:
        name, addr = (s.get("placeName") or "").strip(), (s.get("placeAddress") or "").strip()
        if name:
            out.append({**_cand([name], s.get("latitude"), s.get("longitude"), _state_in(addr),
                                f"{name}, {addr}" if addr else name, s.get("eLoc")), "type": s.get("type")})
    return out


async def textsearch(query: str) -> list[dict]:
    """Mappls text search: villages and towns rank above businesses named after them."""
    q = clip(query)
    return _suggestions(await _get("/search/places/textsearch/json", {"query": q}, f"mappls:text:{q.lower()}"))


async def autosuggest(query: str) -> list[dict]:
    """Mappls autosuggest (used for "did you mean" lists): [{names, lat, lon, state, address, eloc, type}]."""
    q = clip(query)
    return _suggestions(await _get("/search/places/autosuggest/json", {"query": q}, f"mappls:suggest:{q.lower()}"))
