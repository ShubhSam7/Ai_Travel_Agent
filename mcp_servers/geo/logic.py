"""Geo logic: road routing (OSRM), attractions (OSM Overpass), destination guides (Wikivoyage)."""

from __future__ import annotations

import asyncio
import calendar
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus

from backend.app import safety
from backend.app.models import Activity, CostBand, Leg, Mode
from mcp_servers.common import fares, ola
from mcp_servers.common.geocode import Place, geocode, haversine_km
from mcp_servers.common.http import fetch_json
from mcp_servers.common.knowledge import load_yaml
from mcp_servers.common.osm import find_places

OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"
WIKIVOYAGE_API = "https://en.wikivoyage.org/w/api.php"

# interest -> (category label, [(tag, allowed values or None=any, extra required tag or None)])
INTEREST_TAGS: dict[str, tuple[str, list[tuple[str, list[str] | None, str | None]]]] = {
    "sightseeing": ("sightseeing", [("tourism", ["attraction", "viewpoint"], None),
                                    ("historic", ["fort", "castle", "monument", "palace", "ruins", "archaeological_site"], None)]),
    "culture": ("culture", [("tourism", ["museum", "gallery"], None), ("amenity", ["place_of_worship"], "wikidata"),
                            ("historic", ["memorial", "monastery", "temple"], None)]),
    # Peaks/passes/glaciers: OSM hiking-route relations are mostly village-to-village paths and drown the list.
    "trekking": ("trek", [("natural", ["peak", "saddle", "glacier", "ridge"], None), ("mountain_pass", ["yes"], None),
                          ("route", ["hiking"], "wikidata")]),
    "nature": ("nature", [("natural", ["waterfall", "cave_entrance", "hot_spring", "bay", "cape", "beach"], None),
                          ("water", ["lake", "reservoir"], None), ("leisure", ["nature_reserve"], None),
                          ("boundary", ["national_park", "protected_area"], None)]),
    "water": ("water", [("natural", ["beach"], None), ("leisure", ["water_park", "marina"], None),
                        ("shop", ["scuba_diving"], None), ("amenity", ["dive_centre"], None),
                        ("sport", ["scuba_diving", "surfing", "canoe", "rafting", "kayaking", "water_ski", "kitesurfing", "swimming"], None)]),
    "beach": ("water", [("natural", ["beach"], None)]),  # leisure=beach_resort is a hotel, not a beach
    "adventure": ("adventure", [("sport", ["paragliding", "climbing", "free_flying", "rafting", "zip_line", "bungee", "skiing", "via_ferrata"], None),
                                ("leisure", ["adventure_park"], None), ("aerialway", ["zip_line", "cable_car", "gondola"], None),
                                ("free_flying:site", None, None)]),
    "food": ("food", [("amenity", ["restaurant", "cafe"], "wikidata"), ("amenity", ["restaurant", "cafe"], "cuisine")]),
}


# interest -> Geoapify categories. Results are then kept only if their raw OSM tags match INTEREST_TAGS,
# so both sources mean the same thing (e.g. only notable temples, only cafes with a cuisine tag).
GEOAPIFY_CATEGORIES: dict[str, list[str]] = {
    "sightseeing": ["tourism.attraction", "tourism.sights.fort", "tourism.sights.castle",
                    "tourism.sights.archaeological_site", "tourism.sights.ruines"],
    "culture": ["entertainment.museum", "entertainment.culture.gallery", "tourism.sights.place_of_worship",
                "tourism.sights.memorial", "tourism.sights.monastery"],
    "trekking": ["natural.mountain"],
    "nature": ["natural.water", "natural.mountain.cave_entrance", "natural.protected_area", "national_park",
               "leisure.park.nature_reserve", "beach"],
    "water": ["beach", "entertainment.water_park", "sport.dive_centre"],
    "beach": ["beach"],
    "adventure": ["entertainment.activity_park", "ski", "tourism.attraction"],
    "food": ["catering.restaurant", "catering.cafe"],
}


def matches(tags: dict[str, str], interest: str) -> bool:
    return any(tag in tags and (values is None or tags[tag] in values) and (extra is None or extra in tags)
               for tag, values, extra in INTEREST_TAGS[interest][1])


def selectors_for(interest: str) -> list[str]:
    out = []
    for tag, values, extra in INTEREST_TAGS[interest][1]:
        sel = f'["{tag}"~"^({"|".join(values)})$"]' if values else f'["{tag}"]'
        out.append(sel + (f'["{extra}"]' if extra else ""))
    return out


def category_for(tags: dict[str, str], requested: list[str]) -> str:
    for interest in requested:
        label, rules = INTEREST_TAGS[interest]
        for tag, values, extra in rules:
            if tag in tags and (values is None or tags[tag] in values) and (extra is None or extra in tags):
                return label
    return INTEREST_TAGS[requested[0]][0]


DEFAULT_INTERESTS = ["sightseeing", "nature"]


def canonical(interests: list[str]) -> list[str]:
    aliases = load_yaml("seasons.yaml").get("interest_aliases", {})
    out = []
    for raw in interests or DEFAULT_INTERESTS:
        key = aliases.get(raw.strip().lower(), raw.strip().lower())
        if key in INTEREST_TAGS and key not in out:
            out.append(key)
    return out or DEFAULT_INTERESTS


@dataclass
class _Drive:
    km: float
    minutes: float
    source: str
    line: list[tuple[float, float]] | None = None  # lat, lon; only fetched when a shut pass could be on the way


async def _drive(a: Place, b: Place, month: int | None) -> _Drive:
    """Ola Maps when OLA_MAPS_API_KEY is set, else the public OSRM server, else straight-line × 1.4."""
    want_line = bool(safety.shut_passes(a, b, month))
    if want_line:
        if full := await ola.drive_line(a.lat, a.lon, b.lat, b.lon):
            return _Drive(full[0], full[1], "ola", full[2])
    elif found := await ola.drive(a.lat, a.lon, b.lat, b.lon):
        return _Drive(*found, "ola")
    url = OSRM_URL.format(lon1=a.lon, lat1=a.lat, lon2=b.lon, lat2=b.lat)
    try:
        data = await fetch_json(url, params={"overview": "full", "geometries": "geojson"} if want_line else {"overview": "false"},
                                ttl=30 * 86_400)
        route = data["routes"][0]
        line = [(lat, lon) for lon, lat in (route.get("geometry") or {}).get("coordinates", [])] if want_line else None
        return _Drive(route["distance"] / 1000, route["duration"] / 60, "osrm", line)
    except (RuntimeError, KeyError, IndexError):
        km = haversine_km(a.lat, a.lon, b.lat, b.lon) * 1.4
        return _Drive(km, km / 45 * 60, "estimate")


async def _open_road(a: Place, b: Place, month: int | None, shut: list[str], tried: tuple[str, ...] = ()) -> tuple[list[_Drive], list[Place]] | None:
    """The drive from `a` to `b` in parts, and the towns it is sent through to keep off passes shut in `month`.
    None when no open road is known. `shut` collects the passes that were in the way."""
    d = await _drive(a, b, month)
    blocked = safety.shut_on_road(d.line, a, b, month)
    if not blocked:
        return [d], []
    if blocked["name"] not in shut:
        shut.append(blocked["name"])
    for name, lat, lon in blocked.get("around", []):
        if name in tried or min(haversine_km(lat, lon, p.lat, p.lon) for p in (a, b)) < 5:
            continue
        town = Place(name, lat, lon, None, "IN")
        first = await _open_road(a, town, month, shut, (*tried, name))
        rest = await _open_road(town, b, month, shut, (*tried, name)) if first else None
        if first and rest:
            return [*first[0], *rest[0]], [*first[1], town, *rest[1]]
    return None


async def road_route(origin: Place, dest: Place, month: int | None = None) -> dict[str, Any]:
    """Driving distance/time + cab and bus cost bands. With the travel `month`, a road over a pass shut then is replaced
    by the open way round; with none, there are no cab or bus options and `closed` names the pass."""
    shut: list[str] = []
    found = await _open_road(origin, dest, month, shut)
    parts, through = found or ([await _drive(origin, dest, month)], [])
    km, minutes = sum(d.km for d in parts), sum(d.minutes for d in parts)
    source = next((s for s in ("estimate", "osrm") if any(d.source == s for d in parts)), "ola")
    bus_cfg = load_yaml("fares.yaml")["bus"]
    hill_states = ("Himachal", "Uttarakhand", "Sikkim", "Ladakh", "Jammu", "Meghalaya")
    hill = any(s in (dest.state or "") or s in (origin.state or "") for s in hill_states)
    if hill and source == "osrm" and km:
        # OSRM assumes free-flowing roads; the mountain stretch (≈ last 40 km) runs ~1.6× slower.
        minutes += minutes * (min(km, 40) / km) * 0.6
    cab = [
        Leg(mode=Mode.cab, from_place=origin.label, to_place=dest.label, duration_min=round(minutes),
            cost=fares.cab_fare(car, km), operator=car, notes="Outstation one-way estimate")
        for car in ("hatchback", "sedan", "suv")
    ]
    bus = [
        Leg(mode=Mode.bus, from_place=origin.label, to_place=dest.label,
            duration_min=round(km / bus_cfg["speed_kmph"] * 60 * (1.2 if hill else 1.0)),
            cost=fares.bus_fare(kind, km), operator=kind,
            booking_url=f"https://www.redbus.in/bus-tickets/{_slug(origin.name)}-to-{_slug(dest.name)}")
        for kind in ("ordinary", "ac_sleeper")
    ] if km > 30 else []
    if any(haversine_km(p.lat, p.lon, *x["at"]) <= x["km"] for p in (origin, dest) for x in bus_cfg["no_sleeper"]):
        bus = bus[:1]
    detour = None
    if through:
        detour = (f"Longer way round through {_and([p.name for p in through])}: {_and(shut)} "
                  f"{'is' if len(shut) == 1 else 'are'} usually closed in {calendar.month_name[month or 1]}. "
                  "Snow can still block this road, so check before you leave")
        bus = bus[:1]  # no sleeper coaches on these roads
        for leg in (*cab, *bus):
            leg.through = [(p.lon, p.lat) for p in through]
    if not found:
        cab, bus = [], []
    return {
        "from": origin.label, "to": dest.label, "distance_km": round(km, 1),
        "drive_hours": round(minutes / 60, 1), "source": source,
        "cab_options": [l.model_dump() for l in cab],
        "bus_options": [l.model_dump() for l in bus],
        "notes": ["Hill roads: add 20-30% time buffer, avoid night driving"] if hill else [],
        "detour": detour, "closed": None if found else _and(shut),
    }


def _and(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_KEEP = re.compile(r"\b(temple|church|mosque|basilica|shrine|monastery|gurudwara|beach|lake|falls|waterfall|fort|"
                       r"palace|museum|cave|island|hill|peak|pass|sanctuary|national park|reserve|dam|monument|heritage|"
                       r"garden|viewpoint|river|glacier|valley|tourist|attraction|park|ghat|lighthouse|bay)\b", re.I)
WIKI_DROP = re.compile(r"\b(village|town|city|taluka|tehsil|district|constituency|railway station|school|college|"
                       r"university|hospital|airport|company|bank|neighbourhood|suburb|panchayat|union territory|"
                       r"census|mandal|block|hotel|road|highway|bridge)\b", re.I)
WIKI_CATEGORY = [
    (re.compile(r"beach|island|bay", re.I), "water"),
    (re.compile(r"peak|pass|glacier|trek|hill\b|ridge", re.I), "trek"),
    (re.compile(r"falls|waterfall|lake|river|sanctuary|national park|reserve|valley|garden|dam|cave", re.I), "nature"),
    (re.compile(r"temple|church|mosque|basilica|shrine|monastery|gurudwara|ghat|museum", re.I), "culture"),
]


async def wiki_places(place: Place, radius_km: float = 10) -> list[Activity]:
    """Notable places with Wikipedia articles near `place` (free, very reliable; max radius 10 km)."""
    data = await fetch_json(WIKI_API, params={
        "action": "query", "generator": "geosearch", "ggscoord": f"{place.lat}|{place.lon}",
        "ggsradius": int(min(radius_km, 10) * 1000), "ggslimit": 100, "prop": "description|coordinates",
        "colimit": "max", "format": "json",  # without colimit only the first 10 pages get coordinates
    }, ttl=30 * 86_400)
    out = []
    for pg in ((data.get("query") or {}).get("pages") or {}).values():
        desc, title = pg.get("description") or "", pg.get("title", "")
        if not WIKI_KEEP.search(f"{title} {desc}") or WIKI_DROP.search(desc) or not pg.get("coordinates"):
            continue
        if title.split(",")[0].strip().lower() == place.name.lower():  # the destination's own article
            continue
        c = pg["coordinates"][0]
        cat = next((label for rx, label in WIKI_CATEGORY if rx.search(f"{title} {desc}")), "sightseeing")
        out.append(Activity(name=title, category=cat, lat=c["lat"], lon=c["lon"],
                            distance_km=round(haversine_km(place.lat, place.lon, c["lat"], c["lon"]), 1),
                            source_url=f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"))
    return out


def _same_spot(a: Activity, sig: Activity, km: float = 2.0) -> bool:
    """A map/Wikipedia entry that is really the curated activity: same category, within 2 km."""
    return (a.category == sig.category and a.lat is not None and sig.lat is not None
            and haversine_km(a.lat, a.lon, sig.lat, sig.lon) <= km)


MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def signature_activities(place: Place, within_km: float = 40) -> list[Activity]:
    """Curated experiences near `place` that map data misses (data/signature_activities.yaml)."""
    out = []
    for s in load_yaml("signature_activities.yaml") or []:
        lat, lon = s["at"]
        dist = haversine_km(place.lat, place.lon, lat, lon)
        if dist > within_km:
            continue
        best = s.get("best") or []
        note = " · ".join(x for x in [s.get("note"), f"Best: {', '.join(MONTH[m - 1] for m in sorted(best))}" if best else None] if x)
        lo, hi = s.get("cost", [None, None])
        out.append(Activity(
            name=s["name"], category=s["category"], lat=lat, lon=lon, distance_km=round(dist, 1),
            open_months=list(range(1, 13)) if s.get("all_year") else sorted(best) or None, closed_months=s.get("closed"),
            cost=CostBand(low_inr=lo, high_inr=hi) if lo is not None else None, season_note=note or None,
            source_url="https://www.google.com/search?q=" + quote_plus(s["name"])))
    return sorted(out, key=lambda a: a.distance_km or 0)


async def add_altitudes(acts: list[Activity]) -> None:
    """Ground height of each place (Open-Meteo elevation, 100 points a call). Left empty when it can't be read."""
    pts = [a for a in acts if a.lat is not None and a.lon is not None]
    for i in range(0, len(pts), 100):
        batch = pts[i:i + 100]
        try:
            data = await fetch_json("https://api.open-meteo.com/v1/elevation", ttl=90 * 86_400, retries=2, timeout=10,
                                    params={"latitude": ",".join(f"{a.lat:.4f}" for a in batch),
                                            "longitude": ",".join(f"{a.lon:.4f}" for a in batch)})
        except Exception:  # noqa: BLE001 — unknown height: winter filtering then leaves mountain places out
            continue
        for a, height in zip(batch, data.get("elevation") or []):
            a.altitude_m = round(height) if height is not None else None


async def nearby_attractions(place: Place, radius_km: float, interests: list[str], limit: int = 40,
                             per_interest: int = 10) -> list[Activity]:
    """Search each selected interest separately (OSM tags + Wikipedia), notable places first, capped per
    interest so one category can't crowd out the rest. Survives an Overpass outage via Wikipedia."""
    requested = canonical(interests)
    selectors = [sel for i in requested for sel in selectors_for(i)]
    osm, wiki = await asyncio.gather(
        find_places([GEOAPIFY_CATEGORIES[i] for i in requested], selectors, place.lat, place.lon,
                    int(radius_km * 1000), overpass_limit=400),
        wiki_places(place, radius_km), return_exceptions=True)
    candidates: list[tuple[int, float, Activity]] = []
    for f in (osm if isinstance(osm, list) else []):
        if not any(matches(f.tags, i) for i in requested):  # Geoapify categories are broader than our tags
            continue
        dist = haversine_km(place.lat, place.lon, f.lat, f.lon)
        notable = 1 if ("wikidata" in f.tags or "wikipedia" in f.tags) else 0
        candidates.append((notable, -dist, Activity(
            name=f.name, category=category_for(f.tags, requested), lat=f.lat, lon=f.lon, distance_km=round(dist, 1),
            cost=CostBand(low_inr=0, high_inr=0) if f.tags.get("fee") == "no" else None, source_url=f.url)))
    wanted_labels = {INTEREST_TAGS[i][0] for i in requested}
    wiki_list = wiki if isinstance(wiki, list) else []
    matching = [a for a in wiki_list if a.category in wanted_labels or a.category == "sightseeing"]
    # Few matches (small town, or OSM down)? Include the other notable sights too — better than an empty list.
    for a in (matching if len(candidates) + len(matching) >= 8 else wiki_list):
        candidates.append((1, -(a.distance_km or 0), a))
    signature = signature_activities(place, within_km=radius_km)  # same area as the map search
    if signature:  # a map entry for the same thing (the paragliding landing site) would show twice
        candidates = [c for c in candidates if not any(_same_spot(c[2], s) for s in signature)]
    for a in signature:  # what the place is known for, ahead of everything else
        candidates.append((2, -(a.distance_km or 0), a))
    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)  # signature, then notable, then nearest
    seen: set[str] = set()
    per_cat: dict[str, int] = {}
    out: list[Activity] = []
    for _, _, a in candidates:
        key = re.sub(r"\W+", "", a.name.lower())
        if key in seen or per_cat.get(a.category, 0) >= per_interest:
            continue
        seen.add(key)
        per_cat[a.category] = per_cat.get(a.category, 0) + 1
        out.append(a)
        if len(out) >= limit:
            break
    return out


SECTIONS = ("Understand", "Get in", "Get around", "See", "Do", "Eat", "Sleep", "Stay safe", "Go next")


async def destination_guide(title: str, max_chars_per_section: int = 1200) -> dict[str, Any]:
    data = await fetch_json(WIKIVOYAGE_API, params={
        "action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
        "titles": title, "format": "json",
    }, ttl=14 * 86_400)
    page = next(iter(data["query"]["pages"].values()))
    if "missing" in page:
        raise ValueError(f"No Wikivoyage article for {title!r}")
    text = page.get("extract", "")
    sections = {"Intro": text.split("\n== ", 1)[0].strip()[:max_chars_per_section]}
    for m in re.finditer(r"\n== (.+?) ==\n(.*?)(?=\n== |\Z)", text, re.S):
        name = m.group(1).strip()
        if name in SECTIONS:
            sections[name] = m.group(2).strip()[:max_chars_per_section]
    return {
        "title": page["title"],
        "url": f"https://en.wikivoyage.org/wiki/{page['title'].replace(' ', '_')}",
        "license": "CC BY-SA 4.0 — Wikivoyage contributors",
        "sections": sections,
    }


# ------------------------------------------------------------------ metro / urban rail

METRO_ROUTES = ("subway", "light_rail", "monorail")


async def metro_info(place: Place, radius_km: float = 20) -> "MetroInfo":
    """Does this city have a metro? Lines and station count from OSM, curated list as fallback."""
    from backend.app.models import MetroInfo  # local import keeps geo importable without backend models at top

    city = place.name
    known = load_yaml("metro.yaml")["systems"].get(city.lower(), [])
    try:
        feats = await find_places(
            [["public_transport.subway", "public_transport.light_rail", "public_transport.monorail"]],
            [f'[route~"^({"|".join(METRO_ROUTES)})$"]', f'[railway=station][station~"^({"|".join(METRO_ROUTES)})$"]'],
            place.lat, place.lon, int(radius_km * 1000), overpass_limit=400, timeout=8, retries=1,  # detail only: fail fast
        )
    except RuntimeError:
        feats = None
    if feats is None:
        return MetroInfo(city=city, has_metro=bool(known), systems=known, source="curated",
                         note="Map data unavailable right now — based on the known list of Indian metro cities.")
    lines, systems, stations = [], set(known), 0
    for f in feats:
        if f.tags.get("route") in METRO_ROUTES:
            ref = f.tags.get("ref") or ""
            label = f.tags.get("name:en") or f.tags.get("name") or ref
            label = re.sub(r"\s*:\s*.*$", "", label)  # "Yellow Line: A → B" → "Yellow Line"
            if label and label not in lines:
                lines.append(label)
            if net := f.tags.get("network:en") or f.tags.get("network"):
                systems.add(net)
        elif f.tags.get("railway") == "station" or f.tags.get("station") in METRO_ROUTES:
            stations += 1
    has = bool(lines or stations >= 3 or known)
    note = None
    if has and stations:
        note = f"{stations} metro stations within {radius_km:.0f} km — handy for reaching railway stations and the airport."
    elif not has:
        note = "No metro here — use autos, app cabs (Ola/Uber/Rapido) or local buses."
    return MetroInfo(city=city, has_metro=has, systems=sorted(systems)[:4], lines=lines[:12], stations=stations,
                     note=note, source="osm" if (lines or stations) else "curated")
