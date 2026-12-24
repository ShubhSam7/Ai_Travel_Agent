"""Roads over a mountain pass that is shut in the travel month are never offered. The router is faked: each road is a
line of points, so a test decides which pass it goes over."""

import datetime as dt

import pytest

from backend.app import planner, safety
from backend.app.graph.agents import critic
from backend.app.graph.agents.research import closed_roads
from backend.app.models import Mode, StopPlan, StopRequest, TravelLeg, TripRequest
from mcp_servers.common.geocode import Place, haversine_km
from mcp_servers.geo import logic as geo

DELHI = Place("Delhi", 28.64, 77.22, "Delhi", "IN")
MANALI = Place("Manali", 32.2432, 77.1892, "Himachal Pradesh", "IN")
KAZA = Place("Kaza", 32.2260, 78.0720, "Himachal Pradesh", "IN")
LEH = Place("Leh", 34.1526, 77.5771, "Ladakh", "IN")
SISSU = Place("Sissu", 32.4790, 77.1230, "Himachal Pradesh", "IN")
ROHTANG = Place("Rohtang Pass", 32.3716, 77.2466, "Himachal Pradesh", "IN")
KUNZUM, JALORI, BARALACHA = (32.3956, 77.6353), (31.5353, 77.3725), (32.7586, 77.42)
PEO, SHIMLA = "Reckong Peo", "Shimla"
OVER = {frozenset(("Manali", "Kaza")): [KUNZUM], frozenset(("Manali", PEO)): [JALORI], frozenset(("Manali", "Leh")): [BARALACHA],
        frozenset(("Delhi", "Leh")): [BARALACHA], frozenset(("Srinagar", "Leh")): [(34.2789, 75.4722)]}


@pytest.fixture
def roads(monkeypatch):
    """Real shapes for the roads that matter: Manali to Kaza over Kunzum, Delhi to Kaza through Kinnaur."""
    async def drive(a, b, month):
        km = haversine_km(a.lat, a.lon, b.lat, b.lon) * 1.6
        mid = OVER.get(frozenset((a.name, b.name)), [])
        return geo._Drive(km, km * 1.5, "ola", [(a.lat, a.lon), *mid, (b.lat, b.lon)])

    async def no_trains(*a, **k):
        return {"trains": []}
    monkeypatch.setattr(geo, "_drive", drive)
    monkeypatch.setattr(planner.rail, "trains_between", no_trains)


def rides(options):
    return [x for o in options for x in o.legs if x.mode in (Mode.bus, Mode.cab)]


async def test_january_kaza_never_offers_a_bus_over_a_closed_pass(roads):
    on = dt.date(2027, 1, 2)
    for a, b in ((MANALI, KAZA), (KAZA, MANALI)):
        direct = await geo.road_route(a, b, month=7)
        found = rides(await planner.transport_options(a.name, a, b.name, b, 2, on=on))
        assert any(x.mode is Mode.bus for x in found)
        for x in found:  # the open road through Kinnaur, never Kunzum or Jalori
            assert len(x.through) == 2 and "Kunzum Pass and Jalori Pass are usually closed in January" in x.notes
            assert "sleeper" not in x.notes and "daytime" not in x.notes
            assert x.duration_min > direct["bus_options"][0]["duration_min"]


async def test_january_delhi_to_kaza_keeps_the_open_kinnaur_road(roads):
    found = rides(await planner.transport_options("Delhi", DELHI, "Kaza", KAZA, 2, on=dt.date(2027, 1, 2)))
    assert found and all(x.through is None and "closed" not in x.notes for x in found)


async def test_january_bus_is_dropped_when_the_way_round_is_shut_too(roads, monkeypatch):
    monkeypatch.setitem(OVER, frozenset((PEO, "Kaza")), [KUNZUM])
    assert await planner.transport_options("Manali", MANALI, "Kaza", KAZA, 2, on=dt.date(2027, 1, 2)) == []


async def test_summer_uses_the_direct_road(roads):
    r = await geo.road_route(MANALI, KAZA, month=7)
    assert not r["detour"] and not r["closed"] and r["bus_options"][0]["through"] is None


async def test_no_open_road_means_no_ride_but_a_flight_can_stay(roads):
    assert (await geo.road_route(MANALI, LEH, month=1))["closed"] == "Baralacha La and Zoji La"
    assert "through Srinagar" in (await geo.road_route(MANALI, LEH, month=4))["detour"]  # Zoji La is open by then
    options = await planner.transport_options("Delhi", DELHI, "Leh", LEH, 2, month=1)  # open dates: the trip's month counts
    assert options and all(any(x.mode is Mode.flight for x in o.legs) for o in options)


def test_tunnel_road_is_open_but_the_pass_itself_is_not():
    tunnel = [(32.2432, 77.1892), (32.40, 77.15), (32.479, 77.123)]
    assert safety.shut_on_road(tunnel, MANALI, SISSU, 1) is None
    assert safety.shut_on_road([(32.2432, 77.1892), (32.3716, 77.2466)], MANALI, ROHTANG, 1)["name"] == "Rohtang Pass"


def test_without_a_router_a_pass_right_between_counts_as_shut():
    assert safety.shut_on_road(None, MANALI, KAZA, 1)["name"] == "Kunzum Pass"
    assert safety.shut_on_road(None, MANALI, KAZA, 7) is None
    assert safety.shut_on_road(None, DELHI, MANALI, 1) is None and safety.shut_on_road(None, MANALI, SISSU, 1) is None


def test_ordinary_trips_are_not_checked():
    assert safety.shut_passes(DELHI, Place("Jaipur", 26.91, 75.79, "Rajasthan", "IN"), 1) == []


def test_plan_says_which_pass_is_shut():
    plan = planner.compose(TripRequest(origin="Manali", destination="Leh", start_date=dt.date(2027, 1, 2), days=4),
                           [StopPlan(name="Leh, Ladakh", lat=34.15, lon=77.58, nights=3)],
                           [TravelLeg(from_name="Manali", to_name="Leh, Ladakh", closed_pass="Baralacha La")])
    assert any("No open road from Manali to Leh: Baralacha La is usually shut" in w for w in plan.warnings)
    review = critic.verdict([], [], False)
    critic.block(review, critic.guard(plan))
    assert review.status == "blocked" and review.summary == "Not ready to use: there is no open road on these dates"


async def test_the_shut_pass_is_named_for_a_leg_with_no_way_to_travel(roads):
    req = TripRequest(origin="Manali", destination="Leh", start_date=dt.date(2027, 1, 2), days=4)
    state = {"request": req, "month": 1, "nights": [3], "origin_p": MANALI, "stop_ps": [LEH], "stop_reqs": [StopRequest(place="Leh")]}
    assert await closed_roads(state) == {0: "Baralacha La and Zoji La", 1: "Baralacha La and Zoji La"}


async def test_map_draws_the_way_round(monkeypatch):
    from backend.app import atlas
    asked = []

    async def fetch(url, **k):
        asked.append(url)
        return {"routes": [{"distance": 1000, "geometry": {"coordinates": [[77.2, 32.2], [78.3, 31.5], [78.1, 32.2]]}}]}
    monkeypatch.setattr(atlas, "fetch_json", fetch)
    assert await atlas.road_line((77.2, 32.2), (78.1, 32.2), [], [(78.3, 31.5)])
    assert asked[0].endswith("/77.2,32.2;78.3,31.5;78.1,32.2")
