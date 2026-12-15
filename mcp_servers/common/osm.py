"""OpenStreetMap places: Geoapify Places API first (when GEOAPIFY_API_KEY is set), public Overpass as fallback.

Geoapify returns each POI's raw OSM tags (`datasource.raw`), so both sources produce the same
OsmFeature and the tag-based classification downstream doesn't care which one answered.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .http import PermanentError, cache, fetch_json

log = logging.getLogger("osm")
GEOAPIFY_URL = "https://api.geoapify.com/v2/places"
GEOAPIFY_LIMIT = 20          # 1 credit per call of up to 20 results (free tier: 3,000 credits/day)
GEOAPIFY_TTL = 30 * 86_400   # Geoapify allows caching results without limit

# The main instance (overpass-api.de) is often saturated and queues requests for 30s+,
# so community mirrors go first and each gets a short per-request timeout.
OVERPASS_MIRRORS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
PER_MIRROR_TIMEOUT = 15.0


@dataclass
class OsmFeature:
    osm_id: str
    name: str
    lat: float
    lon: float
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def url(self) -> str:
        kind, _, num = self.osm_id.partition("/")
        return f"https://www.openstreetmap.org/{kind}/{num}"


async def overpass(selectors: list[str], lat: float, lon: float, radius_m: int, limit: int = 200,
                   timeout: float | None = None, retries: int = 2) -> list[OsmFeature]:
    """Run `nwr(around)[selector];` for each selector and return named features (ways/relations use their center)."""
    around = f"(around:{radius_m},{lat:.5f},{lon:.5f})"
    body = "".join(f"nwr{around}{sel}[name];" for sel in selectors)
    query = f"[out:json][timeout:15];({body});out center tags {limit};"
    data = await fetch_json(OVERPASS_MIRRORS, method="POST", data={"data": query}, ttl=7 * 86_400,
                            timeout=timeout or PER_MIRROR_TIMEOUT, retries=retries)
    out: list[OsmFeature] = []
    for el in data.get("elements", []):
        tags: dict[str, Any] = el.get("tags", {})
        lat_ = el.get("lat") or el.get("center", {}).get("lat")
        lon_ = el.get("lon") or el.get("center", {}).get("lon")
        if lat_ is None or not tags.get("name"):
            continue
        if name := display_name(tags):
            out.append(OsmFeature(f"{el['type']}/{el['id']}", name, lat_, lon_, tags))
    return out


def _geoapify_key() -> str | None:
    from backend.app.config import get_settings

    return get_settings().geoapify_api_key


# Characters outside Latin script (Devanagari, Tibetan, Bengali …): stripped from mixed names.
_NON_LATIN = re.compile(r"[^\x00-\x7F\u00C0-\u024F\u1E00-\u1EFF\u2000-\u206F]+")


def display_name(tags: dict, fallback: str | None = None) -> str | None:
    """A name the UI can show: the English/Latin tag if there is one, else the local name with any
    non-Latin script removed ("འགྲེམས་སྟོན། Museum" → "Museum"). None when too little Latin is left."""
    for k in ("name:en", "int_name", "name:latin", "official_name:en"):
        if (v := (tags.get(k) or "").strip()) and not _NON_LATIN.search(v):
            return v
    raw = (tags.get("name") or fallback or "").strip()
    cleaned = re.sub(r"\s{2,}", " ", _NON_LATIN.sub(" ", raw)).strip(" -–—|/,;:()[]")
    cleaned = re.sub(r"\(\s*\)|\[\s*\]", "", cleaned).strip()
    return cleaned if len(re.findall(r"[A-Za-z\u00C0-\u024F]", cleaned)) >= 3 else None


def _feature(f: dict) -> OsmFeature | None:
    p = f.get("properties") or {}
    raw = dict((p.get("datasource") or {}).get("raw") or {})
    name = display_name(raw, p.get("name"))
    lon, lat = (f.get("geometry") or {}).get("coordinates", [None, None])[:2]
    if not name or lat is None:  # unnamed, or no readable English/Latin name
        return None
    raw.setdefault("name", name)
    kind = {"n": "node", "w": "way", "r": "relation"}.get(str(raw.pop("osm_type", "")), "node")
    oid = raw.pop("osm_id", None) or p.get("place_id")
    tags = {k: str(v) for k, v in raw.items() if k not in ("lat", "lon")}
    return OsmFeature(f"{kind}/{abs(int(oid)) if str(oid).lstrip('-').isdigit() else oid}", name, lat, lon, tags)


async def geoapify(categories: list[str], lat: float, lon: float, radius_m: int, limit: int = GEOAPIFY_LIMIT,
                   timeout: float = 15.0) -> list[OsmFeature]:
    """Named POIs in `categories` within `radius_m`, nearest first. Cached 30 days per
    (lat, lon rounded to 3 decimals, categories, radius). Raises RuntimeError on failure."""
    key = _geoapify_key()
    if not key:
        raise RuntimeError("GEOAPIFY_API_KEY not set")
    cats = ",".join(sorted(set(categories)))
    lat3, lon3 = round(lat, 3), round(lon, 3)
    ck = f"geoapify:{lat3}:{lon3}:{cats}:{radius_m}:{limit}"
    if (hit := cache().get(ck)) is None:
        t0 = time.perf_counter()
        try:
            hit = await fetch_json(GEOAPIFY_URL, params={
                "categories": cats, "filter": f"circle:{lon3},{lat3},{radius_m}",
                "bias": f"proximity:{lon3},{lat3}", "limit": limit, "lang": "en", "apiKey": key,
            }, ttl=0, retries=2, timeout=timeout)
        except PermanentError as e:  # bad category, bad key, quota (429 is retried first by fetch_json)
            raise RuntimeError(f"geoapify {e.status}") from e
        cache().set(ck, hit, GEOAPIFY_TTL)
        log.info("geoapify %s r=%sm: %d results in %.2fs", cats, radius_m, len(hit.get("features", [])), time.perf_counter() - t0)
    return [x for f in hit.get("features", []) if (x := _feature(f))]


async def find_places(groups: list[list[str]], selectors: list[str], lat: float, lon: float, radius_m: int,
                      overpass_limit: int = 200, timeout: float | None = None, retries: int = 2) -> list[OsmFeature]:
    """Geoapify (one call per category group) when a key is set; Overpass when there's no key or Geoapify fails."""
    if _geoapify_key() and groups:
        try:
            out, seen = [], set()
            for feats in await asyncio.gather(*(geoapify(g, lat, lon, radius_m) for g in groups)):
                for f in feats:
                    if f.osm_id not in seen:
                        seen.add(f.osm_id)
                        out.append(f)
            return out
        except RuntimeError as e:
            log.warning("geoapify failed (%s), falling back to Overpass", e)
    return await overpass(selectors, lat, lon, radius_m, limit=overpass_limit, timeout=timeout, retries=retries)


GEOAPIFY_GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"


async def geoapify_geocode(text: str) -> list[dict]:
    """Geoapify forward geocoding in India (last-resort place resolver): [{names, lat, lon, state}].
    Cached under our own key so the API key never lands in the cache."""
    key = _geoapify_key()
    if not key:
        return []
    ck = f"geoapify:geocode:{text.lower().strip()}"
    if (hit := cache().get(ck)) is None:
        try:
            hit = await fetch_json(GEOAPIFY_GEOCODE_URL, params={
                "text": text, "filter": "countrycode:in", "format": "json", "limit": 5, "lang": "en", "apiKey": key,
            }, ttl=0, retries=2, timeout=15)
        except RuntimeError as e:
            log.warning("geoapify geocode failed: %s", str(e).replace(key, "<key>"))
            return []
        cache().set(ck, hit, GEOAPIFY_TTL)
    out = []
    for r in hit.get("results") or []:
        names = [str(r[f]) for f in ("name", "village", "suburb", "town", "city", "county") if r.get(f)]
        if names and r.get("lat") is not None:
            out.append({"names": names, "lat": r["lat"], "lon": r["lon"], "state": r.get("state")})
    return out
