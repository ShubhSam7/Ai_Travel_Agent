"""Trip place resolution with the LLM normaliser (mocked): typos, wrong-state outliers, regression list."""

import httpx
import pytest
import respx

from backend.app import llm, places
from mcp_servers.common import geocode as gc
from mcp_servers.common.geocode import Place

OPEN_METEO = {
    "Lalitpur": {"name": "Lalitpur", "latitude": 24.69, "longitude": 78.42, "admin1": "Uttar Pradesh", "population": 126475},
    "Delhi": {"name": "New Delhi", "latitude": 28.61, "longitude": 77.21, "admin1": "National Capital Territory of Delhi",
              "population": 317797},
}


def open_meteo(request):
    hit = OPEN_METEO.get(request.url.params["name"])
    return httpx.Response(200, json={"results": [{**hit, "country_code": "IN"}] if hit else []})


@pytest.fixture
def fake_llm(monkeypatch):
    """The LLM answers from a fixed table; records what it was asked."""
    asked: list[str] = []
    table = {"Jibhee": "Jibhi, Kullu, Himachal Pradesh", "Kheergnga": "Kheerganga, Kullu, Himachal Pradesh",
             "Jibhi": "Jibhi, Kullu, Himachal Pradesh"}

    async def complete_json(role, messages, model, **kw):
        names = eval(messages[1]["content"].split("Fix these: ", 1)[1])  # the list we sent
        asked.extend(names)
        return model(places=[{"input": n, "canonical": table.get(n, n)} for n in names])

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "complete_json", complete_json)
    return asked


@respx.mock
async def test_regression_small_himachal_places_never_land_in_uttar_pradesh():
    respx.get(gc.GEOCODE_URL).mock(side_effect=open_meteo)
    out = await places.resolve_trip(["Lalitpur", "Delhi", "Jibhi", "Sohja", "Tirthan"])
    got = {name: (p.name, p.state) for name, p in out}
    assert got["Jibhi"] == ("Jibhi", "Himachal Pradesh")
    assert got["Sohja"] == ("Shoja", "Himachal Pradesh")
    assert got["Tirthan"] == ("Tirthan Valley", "Himachal Pradesh")
    assert got["Lalitpur"][1] == "Uttar Pradesh"
    assert all(p.state != "Uttar Pradesh" for n, p in out if n in ("Jibhi", "Sohja", "Tirthan"))


@respx.mock
async def test_typo_the_geocoder_cant_find_is_fixed_by_the_llm(fake_llm):
    respx.get(gc.GEOCODE_URL).mock(side_effect=open_meteo)
    p, used = await places.resolve("Jibhee", ["Delhi", "Shoja"])
    assert (p.name, p.state, used) == ("Jibhi", "Himachal Pradesh", "Jibhi, Kullu, Himachal Pradesh")
    await places.resolve("Jibhee", ["Delhi", "Shoja"])
    assert fake_llm == ["Jibhee"]  # second time from cache


async def test_llm_answer_without_a_state_is_ignored(monkeypatch):
    async def complete_json(role, messages, model, **kw):
        return model(places=[{"input": "Xyzzy", "canonical": "Somewhere nice"}])

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "complete_json", complete_json)
    assert await places.normalize_places(["Xyzzy"]) == {}


async def test_no_llm_means_no_fix():
    assert await places.normalize_places(["Jibhee"], ["Delhi"]) == {}  # AI is off in tests by default


async def test_outlier_stop_in_another_state_is_re_resolved_with_trip_context(monkeypatch, fake_llm):
    where = {"Delhi": (28.61, 77.21, "Delhi"), "Kasol": (32.01, 77.31, "Himachal Pradesh"),
             "Tosh": (32.02, 77.45, "Himachal Pradesh"), "Manali": (32.24, 77.19, "Himachal Pradesh"),
             "Jibhi": (25.40, 82.10, "Uttar Pradesh"),  # a same-named place far from the rest of the trip
             "Jibhi, Kullu, Himachal Pradesh": (31.59, 77.36, "Himachal Pradesh")}

    async def fake_geocode(name):
        lat, lon, st = where[name]
        return Place(name.split(",")[0], lat, lon, st, "IN")

    monkeypatch.setattr(places, "geocode", fake_geocode)
    out = await places.resolve_trip(["Delhi", "Kasol", "Tosh", "Manali", "Jibhi"])
    assert out[4][0] == "Jibhi, Kullu, Himachal Pradesh" and out[4][1].state == "Himachal Pradesh"
    assert fake_llm == ["Jibhi"]  # only the outlier was sent to the LLM
