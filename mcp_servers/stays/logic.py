"""Stays from OpenStreetMap (via Geoapify, or Overpass) + price bands + booking-site deep links.

No free, ToS-compliant API exists for Airbnb/Booking inventory, so we list real places from OSM
and hand the user pre-filled search links for live prices.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote, urlencode

from backend.app.models import CostBand, Stay, StayKind
from mcp_servers.common import fares
from mcp_servers.common.geocode import Place, haversine_km
from mcp_servers.common.osm import find_places

OSM_KIND = {
    "hostel": StayKind.hostel,
    "guest_house": StayKind.guest_house,
    "hotel": StayKind.hotel,
    "motel": StayKind.hotel,
    "apartment": StayKind.apartment,
    "chalet": StayKind.apartment,
    "camp_site": StayKind.camp,
}


def classify(tags: dict[str, str]) -> tuple[StayKind, str]:
    """Return (StayKind, fare-table key). Homestays are tagged as guest houses in OSM; detect by name."""
    kind = OSM_KIND.get(tags.get("tourism", ""), StayKind.hotel)
    name = tags.get("name", "").lower()
    if "homestay" in name or "home stay" in name or tags.get("guest_house") == "homestay":
        return StayKind.homestay, "homestay"
    if "hostel" in name or "zostel" in name or "backpacker" in name:
        return StayKind.hostel, "hostel"
    if kind is StayKind.hotel:
        stars = tags.get("stars", "")[:1]
        return kind, {"4": "hotel_4", "5": "hotel_5"}.get(stars, "hotel")
    return kind, kind.value


async def find_stays(place: Place, radius_km: float, kinds: list[str] | None, peak: bool, limit: int) -> list[Stay]:
    wanted = {StayKind(k) for k in kinds} if kinds else None
    # Three Geoapify calls (20 nearest each) so hotels don't crowd hostels, homestays and camps out.
    groups = [["accommodation.hotel", "accommodation.motel"], ["accommodation.hostel", "accommodation.guest_house"],
              ["accommodation.apartment", "accommodation.chalet", "camping.camp_site"]]
    feats = await find_places(groups, [f'[tourism~"^({"|".join(OSM_KIND)})$"]'], place.lat, place.lon,
                              int(radius_km * 1000), overpass_limit=300)
    ranked, seen = [], set()
    for f in feats:
        if f.name.lower() in seen:  # same place mapped as both a point and a building outline
            continue
        seen.add(f.name.lower())
        kind, fare_key = classify(f.tags)
        if wanted and kind not in wanted:
            continue
        dist = haversine_km(place.lat, place.lon, f.lat, f.lon)
        has_contact = any(k in f.tags for k in ("website", "contact:website", "phone", "contact:phone"))
        stay = Stay(
            name=f.name, kind=kind, lat=f.lat, lon=f.lon,
            price_per_night=fares.stay_band(fare_key, peak),
            booking_url=f.tags.get("website") or f.tags.get("contact:website")
            or "https://www.google.com/search?q=" + quote(f"{f.name} {place.name}"),
            source=f.url,
        )
        ranked.append((has_contact, -dist, stay))
    ranked.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return _diverse([s for *_, s in ranked], limit)


def _diverse(stays: list[Stay], limit: int) -> list[Stay]:
    """Round-robin across kinds so hostels/homestays aren't drowned out by hotels."""
    buckets: dict[StayKind, list[Stay]] = {}
    for s in stays:
        buckets.setdefault(s.kind, []).append(s)
    out: list[Stay] = []
    while len(out) < limit and any(buckets.values()):
        for k in list(buckets):
            if buckets[k]:
                out.append(buckets[k].pop(0))
                if len(out) == limit:
                    break
    return out


def booking_links(place: str, checkin: date, checkout: date, guests: int = 2) -> dict[str, str]:
    ci, co = checkin.isoformat(), checkout.isoformat()
    return {
        "airbnb": f"https://www.airbnb.co.in/s/{quote(place)}/homes?" + urlencode({"checkin": ci, "checkout": co, "adults": guests}),
        "booking": "https://www.booking.com/searchresults.html?" + urlencode(
            {"ss": place, "checkin": ci, "checkout": co, "group_adults": guests, "no_rooms": 1}),
        "google_hotels": "https://www.google.com/travel/search?" + urlencode({"q": f"stays in {place} {ci} to {co}"}),
        "hostels_search": "https://www.google.com/search?" + urlencode({"q": f"hostels in {place} zostel hostelworld"}),
    }


def estimate_stay_cost(kind: str, nights: int, rooms: int = 1, peak: bool = False) -> CostBand:
    per = fares.stay_band(kind, peak)
    return CostBand(low_inr=per.low_inr * nights * rooms, high_inr=per.high_inr * nights * rooms)
