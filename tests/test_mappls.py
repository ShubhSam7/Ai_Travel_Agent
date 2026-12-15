"""Mappls client (mocked) and the geocoder's name/state checks and fallbacks."""

import httpx
import pytest
import respx

from backend.app.config import get_settings
from mcp_servers.common import geocode as gc
from mcp_servers.common import http, mappls

GEO = f"{mappls.BASE}/search/address/geocode"
SUGGEST = f"{mappls.BASE}/search/places/autosuggest/json"
TEXT = f"{mappls.BASE}/search/places/textsearch/json"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "mappls_api_key", "sekret-mappls")


def cop(**kw):
    return {"houseNumber": "", "village": "", "subLocality": "", "locality": "", "city": "", "district": "",
            "state": "", "formattedAddress": "", **kw}


# Shapes below are what Mappls really returns for a static access_token: names, state, address, eLoc;
# no latitude/longitude (the geocoder looks those up for the address Mappls identified).
JIBHI = {"copResults": cop(village="Jibhi", subDistrict="Banjar", district="Kullu District", state="Himachal Pradesh",
                           formattedAddress="Jibhi, Banjar, Kullu District, Himachal Pradesh, 175123", eLoc="O5BVM0",
                           geocodeLevel="village", confidenceScore=0.2)}


def text(*items):
    return httpx.Response(200, json={"suggestedLocations": [
        {"type": ty, "placeName": n, "placeAddress": a, "eLoc": "X"} for n, a, ty in items]})


@respx.mock
async def test_geocode_parses_dict_shape_without_coordinates_and_keeps_key_out_of_cache(key):
    route = respx.get(GEO).mock(return_value=httpx.Response(200, json=JIBHI))
    out = await mappls.geocode("Jibhi, Himachal Pradesh")
    assert out == [{"names": ["Jibhi", "Banjar", "Kullu District"], "lat": None, "lon": None, "state": "Himachal Pradesh",
                    "address": "Jibhi, Banjar, Kullu District, Himachal Pradesh, 175123", "eloc": "O5BVM0"}]
    assert route.calls[0].request.url.params["access_token"] == "sekret-mappls"
    await mappls.geocode("Jibhi, Himachal Pradesh")
    assert route.call_count == 1  # cached
    assert "sekret" not in http.cache().db.execute("SELECT group_concat(key || value) FROM http").fetchone()[0]


@respx.mock
async def test_geocode_parses_list_shape_and_uses_coordinates_when_present(key):
    respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": [
        cop(locality="Shoja", state="Himachal Pradesh", latitude="31.565", longitude=77.371)]}))
    out = await mappls.geocode("Shoja")
    assert (out[0]["names"], out[0]["lat"], out[0]["lon"]) == (["Shoja"], 31.565, 77.371)


def test_clip_respects_45_characters_at_a_word_boundary():
    long = "Tirthan Valley Gushaini Banjar Kullu District Himachal Pradesh India"
    out = mappls.clip(long)
    assert len(out) <= 45 and long.startswith(out) and not out.endswith((" ", ","))
    assert out == "Tirthan Valley Gushaini Banjar Kullu District"  # ends exactly on a word: kept
    assert mappls.clip("Rohtang Pass Snow Point near Manali Kullu Himachal Pradesh") == "Rohtang Pass Snow Point near Manali Kullu"  # mid-word
    assert mappls.clip("Kasol") == "Kasol"


@respx.mock
async def test_autosuggest_and_textsearch_trim_the_query_and_parse_suggestions(key):
    sug = respx.get(SUGGEST).mock(return_value=text(("Tirthan Valley", "Banjar, Kullu District, Himachal Pradesh", "LOCALITY")))
    txt = respx.get(TEXT).mock(return_value=text(("Landour", "Mussoorie, Dehradun District, Uttarakhand", "LOCALITY")))
    s = await mappls.autosuggest("Tirthan Valley near Gushaini in Banjar Kullu Himachal Pradesh")
    assert len(sug.calls[0].request.url.params["query"]) <= 45
    assert s[0]["names"] == ["Tirthan Valley"] and s[0]["state"] == "Himachal Pradesh" and s[0]["lat"] is None
    tx = await mappls.textsearch("Landour")
    assert (tx[0]["names"], tx[0]["state"], tx[0]["type"]) == (["Landour"], "Uttarakhand", "LOCALITY")
    assert txt.called


async def test_no_key_means_no_mappls_calls():
    with respx.mock(assert_all_called=False) as mock:
        assert await mappls.geocode("Jibhi") == [] and await mappls.autosuggest("Jibhi") == []
        assert await mappls.textsearch("Jibhi") == [] and not mock.calls


@respx.mock
async def test_geocoder_rejects_a_lookalike_name_from_mappls(key):
    respx.get(TEXT).mock(return_value=text(("Kibberlong", "Some District, Uttar Pradesh", "VILLAGE")))
    respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": cop(
        village="Kibberlong", state="Uttar Pradesh", latitude="26.1", longitude="80.2")}))
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={"results": []}))
    with pytest.raises(ValueError):  # "Kibberlong" is a different place from "Kibber": not accepted
        await gc.geocode("Kibber")


@respx.mock
async def test_geocoder_identifies_with_mappls_and_locates_in_the_same_state(key):
    """Text search names the right Landour (Uttarakhand, not Kashmir); coordinates come from a lookup
    restricted to that state, and a business named after the place is skipped."""
    respx.get(TEXT).mock(return_value=text(("Landour Bakehouse", "Landour, Uttarakhand", "POI"),
                                           ("Landour", "Mussoorie, Dehradun District, Uttarakhand", "LOCALITY")))
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={"results": [
        {"name": "Landour", "latitude": 34.0, "longitude": 74.9, "admin1": "Jammu and Kashmir", "country_code": "IN"},
        {"name": "Landour", "latitude": 30.455, "longitude": 78.102, "admin1": "Uttarakhand", "country_code": "IN"}]}))
    p = await gc.geocode("Landour")
    assert (p.name, p.state, p.lat) == ("Landour", "Uttarakhand", 30.455)


@respx.mock
async def test_mappls_error_falls_back_to_open_meteo(key):
    respx.get(TEXT).mock(return_value=httpx.Response(500))
    respx.get(GEO).mock(return_value=httpx.Response(403, json={"error": "invalid token"}))
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={"results": [
        {"name": "Mussoorie", "latitude": 30.45, "longitude": 78.07, "admin1": "Uttarakhand", "country_code": "IN"}]}))
    p = await gc.geocode("Mussoorie")
    assert (p.name, p.state) == ("Mussoorie", "Uttarakhand")


@pytest.mark.parametrize("query, candidate, ok", [
    ("Jibhi", "Jibhi", True), ("Tirthan", "Tirthan Valley", True), ("Dharamshala", "Dharamsala", True),
    ("Delhi", "New Delhi", True), ("Jibhi", "Jibhilon", False), ("Kasol", "Kasauli", False),
    ("Shangarh", "Shamgarh", False), ("Tirthan", "Tirtha", False), ("Kheerganga", "Kheerganga Sunshine Camp", False),
    ("Hampta", "Hampta Pass", True), ("Mcleodganj", "McLeod Ganj", True),
    ("Dharamshāla", "Dharamshala", True),
])
def test_name_matches(query, candidate, ok):
    assert gc.name_matches(query, candidate) is ok


@respx.mock
async def test_state_in_the_query_rejects_a_same_named_place_elsewhere():
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={"results": [
        {"name": "Bir", "latitude": 26.8, "longitude": 81.5, "admin1": "Uttar Pradesh", "country_code": "IN"}]}))
    p = await gc.geocode("Bir, Himachal Pradesh")  # curated, and the UP Bir is never taken
    assert p.state == "Himachal Pradesh"
    with pytest.raises(ValueError):
        await gc.geocode("Birbhum Bir, Himachal Pradesh")
