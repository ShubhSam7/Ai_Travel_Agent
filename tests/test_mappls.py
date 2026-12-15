"""Mappls client (mocked) and the geocoder's name/state checks and fallbacks."""

import httpx
import pytest
import respx

from backend.app.config import get_settings
from mcp_servers.common import geocode as gc
from mcp_servers.common import http, mappls

GEO = f"{mappls.BASE}/search/address/geocode"
SUGGEST = f"{mappls.BASE}/search/places/autosuggest/json"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "mappls_api_key", "sekret-mappls")


def cop(**kw):
    return {"houseNumber": "", "village": "", "subLocality": "", "locality": "", "city": "", "district": "",
            "state": "", "formattedAddress": "", **kw}


@respx.mock
async def test_geocode_parses_dict_shape_and_keeps_key_out_of_cache(key):
    route = respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": cop(
        village="Jibhi", district="Kullu District", state="Himachal Pradesh", latitude="31.5866", longitude="77.3618",
        formattedAddress="Jibhi, Banjar, Kullu District, Himachal Pradesh")}))
    out = await mappls.geocode("Jibhi, Himachal Pradesh")
    assert out == [{"names": ["Jibhi", "Kullu District"], "lat": 31.5866, "lon": 77.3618, "state": "Himachal Pradesh",
                    "address": "Jibhi, Banjar, Kullu District, Himachal Pradesh"}]
    assert route.calls[0].request.url.params["access_token"] == "sekret-mappls"
    await mappls.geocode("Jibhi, Himachal Pradesh")
    assert route.call_count == 1  # cached
    assert "sekret" not in http.cache().db.execute("SELECT group_concat(key || value) FROM http").fetchone()[0]


@respx.mock
async def test_geocode_parses_list_shape_and_skips_results_without_coordinates(key):
    respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": [
        cop(locality="Shoja"),  # eLoc only, no coordinates
        cop(locality="Shoja", state="Himachal Pradesh", latitude=31.565, longitude=77.371)]}))
    assert [c["names"] for c in await mappls.geocode("Shoja")] == [["Shoja"]]


def test_clip_respects_45_characters_at_a_word_boundary():
    long = "Tirthan Valley Gushaini Banjar Kullu District Himachal Pradesh India"
    out = mappls.clip(long)
    assert len(out) <= 45 and long.startswith(out) and not out.endswith((" ", ","))
    assert out == "Tirthan Valley Gushaini Banjar Kullu District"  # ends exactly on a word: kept
    assert mappls.clip("Rohtang Pass Snow Point near Manali Kullu Himachal Pradesh") == "Rohtang Pass Snow Point near Manali Kullu"  # mid-word
    assert mappls.clip("Kasol") == "Kasol"


@respx.mock
async def test_autosuggest_trims_query_and_geocodes_suggestions_without_coordinates(key):
    sug = respx.get(SUGGEST).mock(return_value=httpx.Response(200, json={"suggestedLocations": [
        {"placeName": "Tirthan Valley", "placeAddress": "Banjar, Kullu District, Himachal Pradesh", "eLoc": "ABC123"}]}))
    respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": cop(
        locality="Tirthan Valley", state="Himachal Pradesh", latitude="31.64", longitude="77.43")}))
    out = await mappls.autosuggest("Tirthan Valley near Gushaini in Banjar Kullu Himachal Pradesh")
    assert len(sug.calls[0].request.url.params["query"]) <= 45
    assert out == [{"names": ["Tirthan Valley"], "lat": 31.64, "lon": 77.43, "state": "Himachal Pradesh",
                    "address": "Banjar, Kullu District, Himachal Pradesh"}]


async def test_no_key_means_no_mappls_calls():
    with respx.mock(assert_all_called=False) as mock:
        assert await mappls.geocode("Jibhi") == [] and await mappls.autosuggest("Jibhi") == []
        assert not mock.calls


@respx.mock
async def test_geocoder_uses_mappls_first_and_rejects_a_lookalike_name(key):
    respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": cop(
        village="Kibberlong", state="Uttar Pradesh", latitude="26.1", longitude="80.2")}))
    respx.get(SUGGEST).mock(return_value=httpx.Response(200, json={"suggestedLocations": []}))
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={"results": []}))
    with pytest.raises(ValueError):  # "Kibberlong" is a different place from "Kibber": not accepted
        await gc.geocode("Kibber")


@respx.mock
async def test_geocoder_takes_a_matching_mappls_answer(key):
    respx.get(GEO).mock(return_value=httpx.Response(200, json={"copResults": cop(
        locality="Kheerganga", state="Himachal Pradesh", latitude="31.99", longitude="77.51")}))
    p = await gc.geocode("Kheerganga")
    assert (p.name, p.state, p.lat) == ("Kheerganga", "Himachal Pradesh", 31.99)


@respx.mock
async def test_mappls_error_falls_back_to_open_meteo(key):
    respx.get(GEO).mock(return_value=httpx.Response(403, json={"error": "invalid token"}))
    respx.get(SUGGEST).mock(return_value=httpx.Response(500))
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={"results": [
        {"name": "Mussoorie", "latitude": 30.45, "longitude": 78.07, "admin1": "Uttarakhand", "country_code": "IN"}]}))
    p = await gc.geocode("Mussoorie")
    assert (p.name, p.state) == ("Mussoorie", "Uttarakhand")


@pytest.mark.parametrize("query, candidate, ok", [
    ("Jibhi", "Jibhi", True), ("Tirthan", "Tirthan Valley", True), ("Dharamshala", "Dharamsala", True),
    ("Delhi", "New Delhi", True), ("Jibhi", "Jibhilon", False), ("Kasol", "Kasauli", False),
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
