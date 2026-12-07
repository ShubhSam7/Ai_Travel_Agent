import httpx
import respx

from mcp_servers.weather import logic
from mcp_servers.weather.logic import MonthNormals, Place

GOA = Place("Panjim", 15.49, 73.82, "Goa", "IN")
LEH = Place("Leh", 34.16, 77.58, "Ladakh", "IN")


def test_goa_monsoon_water_sports_is_avoid():
    normals = MonthNormals(avg_max_c=29, avg_min_c=24, avg_rain_mm=900, rainy_days=27)
    v = logic.score_season(GOA, 7, normals, ["water sports"])
    assert v.label == "Avoid"
    assert any("water" in r for r in v.reasons)


def test_goa_december_is_ideal():
    normals = MonthNormals(avg_max_c=33, avg_min_c=21, avg_rain_mm=5, rainy_days=0)
    assert logic.score_season(GOA, 12, normals, ["beaches"]).label == "Ideal"


def test_ladakh_july_rain_shadow_is_good():
    normals = MonthNormals(avg_max_c=25, avg_min_c=12, avg_rain_mm=15, rainy_days=2)
    assert logic.score_season(LEH, 7, normals, ["trekking"]).score >= 8


def test_unknown_state_falls_back_to_defaults():
    v = logic.score_season(Place("Somewhere", 0, 0, "Atlantis", None), 3, None, [])
    assert any("No curated rules" in r for r in v.reasons)


def test_normals_from_daily_averages_per_year():
    daily = {
        "time": ["2023-07-01", "2023-07-02", "2024-07-01", "2024-08-01"],
        "temperature_2m_max": [30, 32, 34, 99],
        "temperature_2m_min": [20, 22, 24, 99],
        "precipitation_sum": [10, 0, 30, 500],
    }
    n = logic.normals_from_daily(daily, 7)
    assert n.avg_max_c == 32 and n.avg_min_c == 22
    assert n.avg_rain_mm == 20  # (10+0)=10 in 2023, 30 in 2024 → mean 20
    assert n.rainy_days == 1


@respx.mock
async def test_geocode_parses_open_meteo():
    respx.get(logic.GEOCODE_URL).mock(
        return_value=httpx.Response(200, json={"results": [
            {"name": "Manali", "latitude": 32.24, "longitude": 77.19, "admin1": "Himachal Pradesh", "country_code": "IN"}
        ]})
    )
    p = await logic.geocode("Manali")
    assert p.state == "Himachal Pradesh"


def _geo(*rows):
    return httpx.Response(200, json={"results": [
        {"name": n, "latitude": 1, "longitude": 2, "admin1": st, "country_code": "IN", "population": pop}
        for n, st, pop in rows
    ]})


@respx.mock
async def test_geocode_prefers_known_place_over_bigger_namesake():
    respx.get(logic.GEOCODE_URL).mock(return_value=_geo(("Manali", "Tamil Nadu", 35248), ("Manali", "Himachal Pradesh", 8096)))
    assert (await logic.geocode("Manali")).state == "Himachal Pradesh"


@respx.mock
async def test_geocode_state_name_uses_anchor_and_hint():
    route = respx.get(logic.GEOCODE_URL).mock(return_value=_geo(("Panjim", "Goa", 114405)))
    await logic.geocode("Goa")
    assert route.calls.last.request.url.params["name"] == "Panjim"


@respx.mock
async def test_geocode_comma_hint_wins():
    respx.get(logic.GEOCODE_URL).mock(return_value=_geo(("Manali", "Tamil Nadu", 35248), ("Manali", "Kerala", None)))
    assert (await logic.geocode("Manali, Kerala")).state == "Kerala"
