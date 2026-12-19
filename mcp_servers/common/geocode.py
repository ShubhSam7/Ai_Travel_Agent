"""Shared India-aware place resolver.

Order: curated places (data/seasons.yaml place_coords) → our cache of resolved places → Mappls (when
MAPPLS_API_KEY is set) → Ola Maps → Open-Meteo (free, no key) → Geoapify (last resort). Every source must
pass the same checks: the returned name matches what was typed ("Tirthan" ↔ "Tirthan Valley" yes,
"Jibhi" ↔ "Jibhilon" no) and, when the query names a state ("Shoja, Kullu, Himachal Pradesh"), the state
agrees. No LLM here (the MCP servers use this too); backend/app/places.py adds the LLM clean-up on top.
"""

from __future__ import annotations

import math
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from pydantic import BaseModel

from . import mappls, ola
from .http import cache, fetch_json
from .knowledge import load_yaml
from .ola import STATES

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
CACHE_TTL = 90 * 86_400
# An Indian name India's own maps don't know, matched by a hamlet across the border ("Konkan" → Azad Kashmir), is a
# wrong match and not a trip abroad: better "not found", which asks the LLM or the traveller.
NOT_ABROAD = ("PK",)


_PLACE_FIELDS = ("name", "lat", "lon", "state", "country_code", "region")


class Place(BaseModel):
    """A resolved place. A Pydantic model (not a dataclass) so planning-graph state checkpoints cleanly;
    still built positionally as before: Place("Jibhi", 31.58, 77.36, "Himachal Pradesh", "IN")."""

    name: str
    lat: float
    lon: float
    state: str | None = None
    country_code: str | None = None
    region: str | None = None  # the travel region this town stands in for: "Konkan" for Ratnagiri

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if len(args) > len(_PLACE_FIELDS):
            raise TypeError(f"Place takes at most {len(_PLACE_FIELDS)} positional arguments")
        super().__init__(**dict(zip(_PLACE_FIELDS, args)), **kwargs)

    @property
    def title(self) -> str:
        """What the traveller sees: "Konkan (Ratnagiri)", or just the town."""
        return f"{self.region} ({self.name})" if self.region else self.name

    @property
    def label(self) -> str:
        return f"{self.title}, {self.state}" if self.state else self.title

    @property
    def query(self) -> str:
        """The town itself, for searches and timetables: "Ratnagiri, Maharashtra"."""
        return f"{self.name}, {self.state}" if self.state else self.name


def norm(s: str) -> str:
    """Lower-case, accents stripped, letters/digits/spaces only ("Dharamshāla" → "dharamshala")."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", s.lower())).strip()


# Words that make a place name longer without making it a different place ("Tirthan Valley", "New Delhi").
GENERIC = {"valley", "pass", "lake", "village", "town", "city", "hill", "hills", "station", "fort", "falls", "waterfall",
           "peak", "top", "dam", "beach", "island", "new", "old", "upper", "lower", "bazaar", "bazar", "nagar", "glacier",
           "camp", "base", "national", "park", "sanctuary", "wildlife", "district", "tehsil", "the"}


def name_matches(query: str, candidate: str) -> bool:
    """Is `candidate` the place the user typed? Exact; the same name plus place-type words only
    ("Tirthan" / "Tirthan Valley", "Delhi" / "New Delhi", but not "Kheerganga" / "Kheerganga Sunshine
    Himalayan Camp"); or a near spelling, at least 90% alike ("Dharamshala" / "Dharamsala", but not
    "Shangarh" / "Shamgarh" or "Jibhi" / "Jibhilon": those go to the LLM fix instead)."""
    q, c = norm(query), norm(candidate)
    if not q or not c:
        return False
    if q == c:
        return True
    qw, cw = set(q.split()), set(c.split())
    if (qw < cw and cw - qw <= GENERIC) or (cw < qw and qw - cw <= GENERIC):
        return True
    # Typos keep the first and last letters ("Dharamshala"/"Dharamsala"); a dropped ending makes another
    # place ("Tirthan"/"Tirtha").
    qs, cs = q.replace(" ", ""), c.replace(" ", "")
    return qs[0] == cs[0] and qs[-1] == cs[-1] and SequenceMatcher(None, q, c).ratio() >= 0.9


def without_state(name: str) -> str:
    """ "Jibhi, Himachal Pradesh" / "Jibhi Himachal Pradesh" → "Jibhi" (Ola titles often carry the state)."""
    out = norm(name)
    for s in STATES:
        out = re.sub(rf"\b{re.escape(norm(s))}\b", " ", out)
    return re.sub(r"\s+", " ", out).strip() or name


def state_of(text: str | None) -> str | None:
    """The Indian state named in `text`, if any ("Kullu, Himachal Pradesh" → "Himachal Pradesh")."""
    t = norm(text or "")
    return next((s for s in sorted(STATES, key=len, reverse=True) if norm(s) in t), None)


def region_of(name: str) -> str | None:
    """The travel region (data/regions.yaml) `name` stands for: "konkan", "Spiti Valley", "Konkan, Maharashtra"."""
    q = re.sub(r" (region|valley|belt|coast|area|side)$", "", norm(name.partition(",")[0]))
    return next((r for r in load_yaml("regions.yaml") if norm(r) == q), None)


def region_place(name: str, near: tuple[float, float] | None = None, state: str | None = None) -> Place | None:
    """The base town for a region, in `state` (or the state typed with it) when the region has one there. The usual
    base is kept unless the rest of the trip (`near`) is over 400 km away and another base is closer."""
    region = region_of(name)
    if not region:
        return None
    bases = [Place(town, lat, lon, st, "IN", region) for town, lat, lon, st in load_yaml("regions.yaml")[region]]
    typed = state_of(name.partition(",")[2])
    for want in (typed, state):
        bases = [b for b in bases if want and _state_ok(want, b.state)] or bases
    if near:
        km = [haversine_km(b.lat, b.lon, *near) for b in bases]
        if km[0] > 400 >= min(km):  # everything is far from Delhi: no reason to leave the usual base
            return bases[km.index(min(km))]
    return bases[0]


def _state_ok(wanted: str | None, got: str | None) -> bool:
    return not wanted or not got or norm(wanted) in norm(got) or norm(got) in norm(wanted)


def _pick(cands: list[dict], query: str, state: str | None) -> Place | None:
    """First candidate ({names, lat, lon, state}) whose name matches and whose state agrees."""
    for c in cands:
        name = next((n for n in c["names"] if name_matches(query, n)), None)
        if name and _state_ok(state, c.get("state")):
            return Place(name, c["lat"], c["lon"], c.get("state") or state, "IN")
    return None


async def _coords(c: dict) -> tuple[float, float] | None:
    """Coordinates for a place Mappls identified but didn't locate: geocode its exact address with Ola,
    then Open-Meteo by name, accepting only an answer in the same state."""
    if c["lat"] is not None and c["lon"] is not None:
        return c["lat"], c["lon"]
    if (g := await ola.geocode(c["address"])) and _state_ok(c["state"], g["state"]) and g["state"]:
        return g["lat"], g["lon"]
    short = f"{c['names'][0]}, {c['state']}" if c["state"] else c["names"][0]
    for a in await ola.autocomplete(short):
        if a["state"] and _state_ok(c["state"], a["state"]) and name_matches(c["names"][0], without_state(a["name"])):
            return a["lat"], a["lon"]
    if (m := await _open_meteo(c["names"][0], c["state"])) is not None:
        return m.lat, m.lon
    return None


async def _mappls(query: str, full: str, state: str | None) -> Place | None:
    """Mappls identifies the place (name, district, state); coordinates come with it or from _coords."""
    if not mappls._key():
        return None
    # Text search ranks the well-known place first (Landour, Mussoorie over a Landour in Kashmir); geocode
    # then finds small villages (Jibhi) and is precise when the query names the state.
    for search in (mappls.textsearch, mappls.geocode):  # geocode is only called if text search found nothing
        for c in await search(full):
            if c.get("type") == "POI" and not any(norm(n) == norm(query) for n in c["names"]):
                continue  # a hotel or shop named after the place, not the place
            name = next((n for n in c["names"] if name_matches(query, n)), None)
            if name and _state_ok(state, c["state"]) and (ll := await _coords(c)):
                return Place(name, ll[0], ll[1], c["state"] or state, "IN")
    return None


async def _ola(query: str, full: str, state: str | None) -> Place | None:
    if (g := await ola.geocode(full)) and name_matches(query, g["name"]) and _state_ok(state, g["state"]):
        return Place(g["name"], g["lat"], g["lon"], g["state"], "IN")
    cands = [{"names": [a["name"]], "lat": a["lat"], "lon": a["lon"], "state": a["state"]}
             for a in await ola.autocomplete(full) if a["state"] and set(a["types"]) & ola.PLACE_TYPES]
    return _pick(cands, query, state)


async def _open_meteo(query: str, state: str | None, country_code: str | None = "IN") -> Place | None:
    params: dict[str, Any] = {"name": query, "count": 10, "language": "en", "format": "json"}
    if country_code:
        params["countryCode"] = country_code
    results = (await fetch_json(GEOCODE_URL, params=params, ttl=30 * 86_400)).get("results") or []
    results = [x for x in results if name_matches(query, x.get("name", ""))]
    if state:
        results = [x for x in results if _state_ok(state, x.get("admin1"))]
    if not results:
        return None

    def rank(x: dict) -> tuple:
        exact = norm(x.get("name", "")) == norm(query)
        return (exact, x.get("population") or 0)

    top = max(results, key=rank)
    return Place(top["name"], top["latitude"], top["longitude"], top.get("admin1"), top.get("country_code"))


async def _geoapify(query: str, full: str, state: str | None) -> Place | None:
    from .osm import geoapify_geocode  # osm is heavier; only needed as the last resort

    return _pick(await geoapify_geocode(full), query, state)


async def geocode(name: str, country_code: str | None = "IN") -> Place:
    """Resolve a place name ("Jibhi", "Shoja, Kullu, Himachal Pradesh", "Goa"). Raises ValueError when
    no source returns a place whose name and state match."""
    seasons = load_yaml("seasons.yaml")
    if m := re.match(r"^(.+?) \(([^)]+)\)(?:,\s*(.+))?$", name.strip()):  # our own "Konkan (Ratnagiri), Maharashtra"
        outer, town, st = m.groups()
        base = next((b for b in load_yaml("regions.yaml").get(region_of(outer) or "", []) if norm(b[0]) == norm(town)), None)
        if base:
            return Place(*base, "IN", region_of(outer))
        if not any(norm(outer) == norm(a) for a in seasons.get("place_coords", {})):
            found = await geocode(f"{town}, {st}" if st else town, country_code)
            return found.model_copy(update={"region": outer})
        name = f"{outer}, {st}" if st else outer
    if country_code == "IN" and (base := region_place(name)):
        return base
    query, _, hint = (part.strip() for part in name.partition(","))
    anchors = seasons.get("state_anchors", {})
    if query in anchors:  # "Goa" -> search "Panjim" inside Goa
        query, hint = anchors[query], hint or query
    state = state_of(hint) or state_of(seasons.get("known_places", {}).get(query, ""))
    for alias, (lat, lon, st, *proper) in seasons.get("place_coords", {}).items():
        if norm(alias) == norm(query) and _state_ok(state, st):
            return Place(proper[0] if proper else alias, lat, lon, st, "IN")  # "Sohja" shows as "Shoja"

    ck = f"place:{norm(name)}"
    if (hit := cache().get(ck)) is not None and hit.get("country_code") not in NOT_ABROAD:
        return Place(**hit)
    full = ", ".join(x for x in (query, hint or state) if x)
    found = None
    if country_code == "IN":
        for source in (lambda: _mappls(query, full, state), lambda: _ola(query, full, state),
                       lambda: _open_meteo(query, state), lambda: _geoapify(query, full, state)):
            if found := await source():
                break
    elif country_code is None:
        found = await _open_meteo(query, None, None)
    if found is None and country_code == "IN" and not state:
        found = await _open_meteo(query, None, None)  # not in India? (Kathmandu, Dubai)
        if found and found.country_code in NOT_ABROAD:
            found = None
    if found is None:
        raise ValueError(f"Could not find a place called {name!r}")
    cache().set(ck, found.model_dump(), CACHE_TTL)
    return found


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
