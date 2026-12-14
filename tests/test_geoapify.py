"""Geoapify Places: OSM-tag parsing, caching by rounded coords, and Overpass fallback."""

import httpx
import pytest
import respx

from backend.app.config import get_settings
from backend.app.models import StayKind
from mcp_servers.common import osm
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo
from mcp_servers.stays import logic as stays

MANALI = Place("Manali", 32.2432, 77.1892, "Himachal Pradesh", "IN")


def feat(name, lat, lon, osm_id=1, osm_type="n", **tags):
    raw = {"osm_id": osm_id, "osm_type": osm_type, "lat": lat, "lon": lon, **({"name": name} if name else {}), **tags}
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"name": name, "datasource": {"sourcename": "openstreetmap", "raw": raw}}}


def fc(*features):
    return httpx.Response(200, json={"type": "FeatureCollection", "features": list(features)})


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "geoapify_api_key", "test-key")


@respx.mock
async def test_parses_osm_tags_skips_unnamed_and_caches(key):
    route = respx.get(osm.GEOAPIFY_URL).mock(return_value=fc(
        feat("Hadimba Temple", 32.248, 77.18, 11, "w", historic="temple", wikidata="Q1"),
        feat(None, 32.25, 77.18, 12, tourism="attraction")))
    a = await osm.geoapify(["tourism.sights"], 32.24321, 77.18921, 5000)
    b = await osm.geoapify(["tourism.sights"], 32.24318, 77.18919, 5000)  # same 3-decimal cell → cache hit
    assert route.call_count == 1 and a == b
    assert [(f.osm_id, f.name, f.tags["historic"]) for f in a] == [("way/11", "Hadimba Temple", "temple")]
    q = route.calls[0].request.url.params
    assert q["filter"] == "circle:77.189,32.243,5000" and q["bias"] == "proximity:77.189,32.243" and q["limit"] == "20"


@respx.mock
async def test_attractions_keep_only_matching_tags(key):
    respx.get(osm.GEOAPIFY_URL).mock(return_value=fc(
        feat("Jogini Falls", 32.26, 77.19, 1, natural="waterfall"),
        feat("Random Shop", 32.25, 77.19, 2, shop="gift")))
    respx.get(url__startswith="https://en.wikipedia.org").mock(return_value=httpx.Response(200, json={}))
    acts = await geo.nearby_attractions(MANALI, 10, ["nature"])
    names = [a.name for a in acts]
    assert "Jogini Falls" in names and "Random Shop" not in names
    # Manali's curated signature (Solang paragliding, 8.6 km) is shown whatever the interests.
    assert names[0] == "Paragliding at Solang Valley"


@respx.mock
async def test_stays_from_geoapify(key):
    respx.get(osm.GEOAPIFY_URL).mock(side_effect=lambda req: fc(
        feat("Zostel Manali", 32.25, 77.18, 3, tourism="hostel")) if "hostel" in req.url.params["categories"]
        else fc())
    out = await stays.find_stays(MANALI, 5, None, False, 5)
    assert [(s.name, s.kind) for s in out] == [("Zostel Manali", StayKind.hostel)]


@respx.mock
async def test_falls_back_to_overpass_on_error(key):
    respx.get(osm.GEOAPIFY_URL).mock(return_value=httpx.Response(401, json={"message": "bad key"}))
    respx.post(osm.OVERPASS_MIRRORS[0]).mock(return_value=httpx.Response(200, json={"elements": [
        {"type": "node", "id": 9, "lat": 32.25, "lon": 77.18, "tags": {"name": "Old Manali Hostel", "tourism": "hostel"}}]}))
    out = await stays.find_stays(MANALI, 5, None, False, 5)
    assert [s.name for s in out] == ["Old Manali Hostel"]


# ---------------------------------------------------------------- readable names, signature activities

@pytest.mark.parametrize("tags, expected", [
    ({"name": "འགྲེམས་སྟོན། Museum"}, "Museum"),                              # mixed: other script stripped
    ({"name": "हिडिम्बा देवी मंदिर", "name:en": "Hadimba Devi Temple"}, "Hadimba Devi Temple"),
    ({"name": "श्री मंदिर (Shri Mandir)"}, "Shri Mandir"),
    ({"name": "Café Mūla"}, "Café Mūla"),                                     # Latin accents are fine
    ({"name": "འགྲེམས་སྟོན།"}, None),                                         # only Tibetan: no name, not ""
    ({"name": "ধর্মশালা"}, None),                                              # only Bengali
    ({"name": "दुकान 7"}, None),                                              # too little Latin left
])
def test_display_name(tags, expected):
    assert osm.display_name(tags) == expected


def test_feature_with_only_non_latin_name_is_skipped():
    assert osm._feature(feat("འགྲེམས་སྟོན།", 32.04, 76.72, 9, tourism="museum")) is None


BIR = Place("Bir", 32.044, 76.723, "Himachal Pradesh", "IN")


async def test_signature_activity_first_and_map_duplicate_dropped(monkeypatch):
    landing = osm.OsmFeature("node/1", "Bir Landing Site", 32.0440, 76.7270, {"sport": "paragliding", "name": "Bir Landing Site"})
    far = osm.OsmFeature("node/2", "Rock climbing wall", 32.0900, 76.7000, {"sport": "climbing", "name": "Rock climbing wall"})

    async def find_places(*a, **k):
        return [landing, far]

    async def no_wiki(*a, **k):
        return []

    monkeypatch.setattr(geo, "find_places", find_places)
    monkeypatch.setattr(geo, "wiki_places", no_wiki)
    acts = await geo.nearby_attractions(BIR, 35, ["adventure"])
    names = [a.name for a in acts]
    assert names[0] == "Tandem paragliding, Billing to Bir"
    assert "Bir Landing Site" not in names  # same spot, same category as the curated entry
    assert "Rock climbing wall" in names     # 5.5 km away: a different thing, kept
    assert acts[0].cost.low_inr == 2500 and "Best: Mar, Apr, May, Oct, Nov" in acts[0].season_note


def test_signature_activities_only_near_their_place():
    assert geo.signature_activities(Place("Delhi", 28.61, 77.21, "Delhi", "IN")) == []
