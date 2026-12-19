from datetime import date

import httpx
import pytest
import respx

from backend.app.models import StayKind
from mcp_servers.common import fares
from mcp_servers.common.geocode import Place
from mcp_servers.common.osm import OVERPASS_MIRRORS
from mcp_servers.geo import logic as geo
from mcp_servers.stays import logic as stays

DDN = Place("Dehradun", 30.32, 78.03, "Uttarakhand", "IN")
MUSSOORIE = Place("Mussoorie", 30.46, 78.07, "Uttarakhand", "IN")
DELHI = Place("New Delhi", 28.63, 77.21, "Delhi", "IN")


def _overpass(*elements):
    return httpx.Response(200, json={"elements": list(elements)})


def _node(i, name, lat, lon, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {"name": name, **tags}}


# ---------- fares ----------

def test_cab_one_way_long_trip_bills_part_of_return():
    assert fares.cab_fare("sedan", 300).low_inr == round(13 * 300 * 1.6, -1)
    assert fares.cab_fare("sedan", 30).low_inr == round(13 * 30, -1)


def test_rail_minimum_fare_applies():
    assert fares.rail_fare("SL", 10).low_inr == 150


def test_peak_season_raises_stay_band():
    assert fares.stay_band("hostel", peak=True).high_inr > fares.stay_band("hostel").high_inr


# ---------- geo ----------

def test_interest_aliases_and_selectors():
    assert geo.canonical(["Rafting", "hiking", "unknown"]) == ["water", "trekking"]
    assert geo.canonical([]) == geo.DEFAULT_INTERESTS
    nature = geo.selectors_for("nature")
    assert any(sel.startswith('["natural"~"^(waterfall|') for sel in nature)
    assert '["free_flying:site"]' in geo.selectors_for("adventure")  # keys with ":" must be quoted


def test_category_for_requires_extra_tag():
    assert geo.category_for({"amenity": "place_of_worship"}, ["culture", "nature"]) == "culture"  # falls back to first
    assert geo.category_for({"natural": "waterfall"}, ["culture", "nature"]) == "nature"


@respx.mock
async def test_road_route_uses_osrm_and_flags_hills():
    respx.get(url__startswith="https://router.project-osrm.org").mock(return_value=httpx.Response(
        200, json={"routes": [{"distance": 250_000, "duration": 6 * 3600}]}))
    r = await geo.road_route(DELHI, DDN)
    assert r["distance_km"] == 250 and r["source"] == "osrm"
    assert 6 < r["drive_hours"] < 7  # only the final mountain stretch is slowed down
    assert {o["operator"] for o in r["cab_options"]} == {"hatchback", "sedan", "suv"}
    assert r["bus_options"][0]["booking_url"].endswith("new-delhi-to-dehradun")
    assert r["notes"]  # Uttarakhand → hill warning


@respx.mock
async def test_road_route_falls_back_when_osrm_down(monkeypatch):
    monkeypatch.setattr("asyncio.sleep", _no_sleep)
    respx.get(url__startswith="https://router.project-osrm.org").mock(return_value=httpx.Response(503))
    r = await geo.road_route(DELHI, DDN)
    assert r["source"] == "estimate" and r["distance_km"] > 200


async def _no_sleep(*_):
    return None


@respx.mock
async def test_nearby_attractions_notable_first_and_dedup():
    respx.post(OVERPASS_MIRRORS[0]).mock(return_value=_overpass(
        _node(1, "Kempty Falls", 30.48, 78.04, natural="waterfall", wikidata="Q1"),
        _node(2, "Tiny Viewpoint", 30.461, 78.071, tourism="viewpoint"),
        _node(3, "Kempty Falls", 30.48, 78.04, natural="waterfall"),
    ))
    acts = await geo.nearby_attractions(MUSSOORIE, 20, ["nature", "sightseeing"])
    assert [a.name for a in acts] == ["Kempty Falls", "Tiny Viewpoint"]
    assert acts[0].category == "nature" and acts[0].source_url.endswith("/node/1")


@respx.mock
async def test_overpass_falls_back_to_mirror(monkeypatch):
    monkeypatch.setattr("asyncio.sleep", _no_sleep)
    respx.post(OVERPASS_MIRRORS[0]).mock(return_value=httpx.Response(504))
    respx.post(OVERPASS_MIRRORS[1]).mock(return_value=_overpass(_node(1, "Gun Hill", 30.46, 78.08, tourism="viewpoint")))
    acts = await geo.nearby_attractions(MUSSOORIE, 5, ["sightseeing"])
    assert acts[0].name == "Gun Hill"


@respx.mock
async def test_destination_guide_extracts_sections():
    text = "Mussoorie is a hill station.\n== Understand ==\nQueen of hills.\n== See ==\nMall Road.\n== Cope ==\nskip me"
    respx.get(geo.WIKIVOYAGE_API).mock(return_value=httpx.Response(200, json={
        "query": {"pages": {"1": {"title": "Mussoorie", "extract": text}}}}))
    g = await geo.destination_guide("Mussoorie")
    assert g["sections"] == {"Intro": "Mussoorie is a hill station.", "Understand": "Queen of hills.", "See": "Mall Road."}
    assert "CC BY-SA" in g["license"]


# ---------- stays ----------

@pytest.mark.parametrize("tags,expected", [
    ({"tourism": "guest_house", "name": "Pine View Homestay"}, (StayKind.homestay, "homestay")),
    ({"tourism": "hostel", "name": "Zostel Mussoorie"}, (StayKind.hostel, "hostel")),
    ({"tourism": "hotel", "name": "Grand", "stars": "5"}, (StayKind.hotel, "hotel_5")),
    ({"tourism": "camp_site", "name": "River Camp"}, (StayKind.camp, "camp")),
])
def test_classify(tags, expected):
    assert stays.classify(tags) == expected


@respx.mock
async def test_find_stays_mixes_kinds_and_filters():
    respx.post(OVERPASS_MIRRORS[0]).mock(return_value=_overpass(
        _node(1, "Hotel A", 30.46, 78.07, tourism="hotel", website="https://a.example"),
        _node(2, "Hotel B", 30.46, 78.07, tourism="hotel"),
        _node(3, "Hotel C", 30.46, 78.07, tourism="hotel"),
        _node(4, "Backpackers Den", 30.46, 78.07, tourism="hostel"),
    ))
    mixed = await stays.find_stays(MUSSOORIE, 5, None, False, 2)
    assert {s.kind for s in mixed} == {StayKind.hotel, StayKind.hostel}
    assert mixed[0].booking_url == "https://a.example"  # has contact info → ranked first
    only = await stays.find_stays(MUSSOORIE, 5, ["hostel"], False, 10)
    assert [s.name for s in only] == ["Backpackers Den"]


def test_booking_links_prefilled():
    links = stays.booking_links("Mussoorie", date(2027, 10, 3), date(2027, 10, 6), 2)
    assert "checkin=2027-10-03" in links["airbnb"] and "group_adults=2" in links["booking"]


def test_estimate_stay_cost():
    c = stays.estimate_stay_cost("guest_house", nights=3, rooms=2)
    assert (c.low_inr, c.high_inr) == (800 * 6, 2000 * 6)


@respx.mock
async def test_short_hill_drive_is_slowed():
    respx.get(url__startswith="https://router.project-osrm.org").mock(return_value=httpx.Response(
        200, json={"routes": [{"distance": 31_000, "duration": 33 * 60}]}))
    r = await geo.road_route(DDN, MUSSOORIE)
    assert r["drive_hours"] == round(33 * 1.6 / 60, 1)


@respx.mock
async def test_find_stays_dedups_same_place():
    respx.post(OVERPASS_MIRRORS[0]).mock(return_value=_overpass(
        _node(1, "Bunkotel", 30.46, 78.07, tourism="hostel"), _node(2, "Bunkotel", 30.46, 78.07, tourism="hostel")))
    assert [s.name for s in await stays.find_stays(MUSSOORIE, 5, None, False, 10)] == ["Bunkotel"]


@respx.mock
async def test_only_wikimedia_gets_the_contact(monkeypatch):
    from backend.app.config import get_settings
    from mcp_servers.common.http import fetch_json

    wiki = respx.get("https://en.wikivoyage.org/w/api.php").mock(return_value=httpx.Response(200, json={}))
    other = respx.get("https://wikipedia.org.example.com/x").mock(return_value=httpx.Response(200, json={}))
    monkeypatch.setattr(get_settings(), "wikimedia_contact", "https://trip.example")
    await fetch_json("https://en.wikivoyage.org/w/api.php", ttl=0)
    await fetch_json("https://wikipedia.org.example.com/x", ttl=0)
    assert "(https://trip.example)" in wiki.calls[0].request.headers["user-agent"]
    assert "trip.example" not in other.calls[0].request.headers["user-agent"]
    monkeypatch.setattr(get_settings(), "wikimedia_contact", None)
    await fetch_json("https://en.wikivoyage.org/w/api.php", ttl=0)
    assert "trip" not in wiki.calls[1].request.headers["user-agent"].lower()
