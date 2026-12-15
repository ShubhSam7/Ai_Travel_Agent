"""Rough flight options: airport choice, when a flight is offered, stops, fares, and the planner option."""

import datetime as dt

import pytest

from backend.app import planner
from backend.app.models import Mode
from mcp_servers.common import flights
from mcp_servers.common.geocode import Place

LALITPUR = Place("Lalitpur", 24.690, 78.419, "Uttar Pradesh", "IN")
KAZIRANGA = Place("Kaziranga", 26.589, 93.408, "Assam", "IN")
DELHI = Place("Delhi", 28.614, 77.209, "Delhi", "IN")
AGRA = Place("Agra", 27.176, 78.008, "Uttar Pradesh", "IN")
LEH = Place("Leh", 34.164, 77.585, "Ladakh", "IN")
MANALI = Place("Manali", 32.243, 77.189, "Himachal Pradesh", "IN")
GOA = Place("Panjim", 15.499, 73.828, "Goa", "IN")


@pytest.mark.parametrize("place, code", [(LALITPUR, "BHO"), (KAZIRANGA, "GAU"), (DELHI, "DEL"), (MANALI, "KUU")])
def test_best_airport_weighs_size_against_distance(place, code):
    assert flights.best_airport(place)[0].code == code


def test_no_flight_for_short_legs():
    assert flights.estimate(DELHI, AGRA) is None


def test_long_road_unlocks_a_flight_even_when_the_straight_line_is_short():
    assert flights.estimate(DELHI, LEH) is None                     # ~610 km straight
    fe = flights.estimate(DELHI, LEH, road_km=1000)                  # ~1,000 km over the passes
    assert (fe.origin.code, fe.dest.code, fe.stops) == ("DEL", "IXL", 0)


def test_two_city_airports_likely_need_a_connection_and_cost_more():
    nonstop = flights.estimate(DELHI, GOA)
    via_hub = flights.estimate(LALITPUR, KAZIRANGA, dt.date(2027, 1, 3), travelers=3)
    assert nonstop.stops == 0 and (via_hub.origin.code, via_hub.dest.code, via_hub.stops) == ("BHO", "GAU", 1)
    assert via_hub.minutes > nonstop.minutes and via_hub.cost.low_inr > 5000
    assert "2027-01-03" in via_hub.booking_url and "3%20adults" in via_hub.booking_url
    assert "likely 1 stop" in via_hub.notes


async def test_planner_offers_a_door_to_door_flight(monkeypatch):
    from tests.test_planner import _fake_road

    async def no_trains(*a, **k):
        return {"trains": [], "origin_stations": [], "destination_stations": []}

    monkeypatch.setattr(planner.rail, "trains_between", no_trains)
    monkeypatch.setattr(planner.geo, "road_route", _fake_road())
    opts = await planner.transport_options("Lalitpur", LALITPUR, "Kaziranga", KAZIRANGA, 3, on=dt.date(2027, 1, 3))
    fly = next(o for o in opts if any(l.mode is Mode.flight for l in o.legs))
    assert [l.mode for l in fly.legs][1] is Mode.flight and len(fly.legs) == 3  # road, flight, road
    assert fly.legs[1].booking_url.startswith("https://www.google.com/travel/flights")
    assert fly.group_cost.low_inr >= 3 * fly.legs[1].cost.low_inr  # fares are per person
