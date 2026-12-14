"""Ola Maps: road routes first, OSRM when Ola refuses, geocoding fallback, and no key in cache or logs."""

import logging

import httpx
import pytest
import respx

from backend.app.config import get_settings
from mcp_servers.common import geocode as gc
from mcp_servers.common import http, ola
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo

DELHI = Place("Delhi", 28.6139, 77.2090, "Delhi", "IN")
MANALI = Place("Manali", 32.2432, 77.1892, "Himachal Pradesh", "IN")
OLA_ROUTE = "https://api.olamaps.io/routing/v1/directions"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "ola_maps_api_key", "sekret-ola-key")


@respx.mock
async def test_road_route_uses_ola_and_caches_without_key(key, tmp_path):
    route = respx.post(OLA_ROUTE).mock(return_value=httpx.Response(200, json={
        "status": "SUCCESS", "routes": [{"legs": [{"distance": 530377, "duration": 33881}]}]}))
    a = await geo.road_route(DELHI, MANALI)
    b = await geo.road_route(DELHI, MANALI)
    assert route.call_count == 1
    assert a["source"] == "ola" and a["distance_km"] == 530.4 and a["drive_hours"] == 9.4 == b["drive_hours"]
    assert "sekret-ola-key" not in http.cache().db.execute("SELECT group_concat(key || value) FROM http").fetchone()[0]


@respx.mock
async def test_road_route_falls_back_to_osrm_when_ola_refuses(key):
    respx.post(OLA_ROUTE).mock(return_value=httpx.Response(403, json={"message": "Domain  is not allowed."}))
    respx.get(url__startswith="https://router.project-osrm.org").mock(return_value=httpx.Response(
        200, json={"routes": [{"distance": 540_000, "duration": 30_000}]}))
    r = await geo.road_route(DELHI, MANALI)
    assert r["source"] == "osrm" and r["distance_km"] == 540


@respx.mock
async def test_geocode_falls_back_to_ola_for_small_places(key):
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={}))
    respx.get("https://api.olamaps.io/places/v1/geocode").mock(return_value=httpx.Response(200, json={
        "geocodingResults": [{"name": "Barot", "types": ["locality"],
                              "geometry": {"location": {"lat": 32.04, "lng": 76.84}},
                              "address_components": [{"types": ["administrative_area_level_1"],
                                                      "long_name": "Himachal Pradesh"}]}]}))
    p = await gc.geocode("Barot")
    assert (p.name, p.state, p.lat) == ("Barot", "Himachal Pradesh", 32.04)


def test_httpx_log_lines_hide_keys(caplog):
    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info('HTTP Request: %s %s "%s"', "GET",
                                        "https://api.olamaps.io/x?address=a&api_key=sekret-ola-key", "200")
    assert "HTTP Request" in caplog.text and "sekret-ola-key" not in caplog.text


@respx.mock
async def test_geocode_uses_ola_autocomplete_when_geocoders_miss(key):
    # "Mawlynnong": not in Open-Meteo; Ola's geocoder has no town for it; autocomplete knows it as an address.
    respx.get(gc.GEOCODE_URL).mock(return_value=httpx.Response(200, json={}))
    respx.get("https://api.olamaps.io/places/v1/geocode").mock(return_value=httpx.Response(200, json={"geocodingResults": []}))
    respx.get("https://api.olamaps.io/places/v1/autocomplete").mock(return_value=httpx.Response(200, json={"predictions": [
        {"types": ["lodging"], "structured_formatting": {"main_text": "Mawlynnong GuestHouse"},
         "terms": [{"value": "Mawlynnong GuestHouse"}, {"value": "Meghalaya"}], "geometry": {"location": {"lat": 1, "lng": 2}}},
        {"types": ["street_address"], "structured_formatting": {"main_text": "Mawlynnong"},
         "terms": [{"value": "Mawlynnong"}, {"value": "Meghalaya"}, {"value": "793110"}],
         "geometry": {"location": {"lat": 25.2017, "lng": 91.916}}}]}))
    p = await gc.geocode("Mawlynnong")
    assert (p.name, p.state, p.lat) == ("Mawlynnong", "Meghalaya", 25.2017)
    assert await ola.suggestions("Mawlynnong") == ["Mawlynnong, Meghalaya"]  # the guest house isn't a place
