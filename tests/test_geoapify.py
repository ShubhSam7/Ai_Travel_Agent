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
    assert [a.name for a in acts] == ["Jogini Falls"]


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
