"""RailRadar live check: times, running days shifted to the boarding station, missing trains, no-key skip."""

import datetime as dt

import httpx
import pytest
import respx

from backend.app.config import get_settings
from backend.app.models import CostBand, Leg, Mode, RouteOption
from mcp_servers.rail import railradar

URL = f"{railradar.BASE}/trains/12951"


def record(run_days, dep_day=1, arr_day=2):
    return {"success": True, "data": {
        "train": {"number": "12951", "name": "Mumbai Rajdhani", "runDays": run_days},
        "route": [{"station": {"code": "MMCT"}, "departure": "17:00", "departureDay": dep_day},
                  {"station": {"code": "NDLS"}, "arrival": "08:32", "arrivalDay": arr_day}]}}


def opts():
    leg = Leg(mode=Mode.train, from_place="Mumbai Central (MMCT)", to_place="New Delhi (NDLS)", depart="16:35",
              duration_min=900, cost=CostBand(low_inr=1, high_inr=2), operator="12951 Rajdhani",
              notes="Arrives 08:00 (+1 day) · classes: 3A · timetable as of 2016, verify before booking")
    return [RouteOption(label="Fastest", legs=[leg])]


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "railradar_api_key", "rg_test")
    monkeypatch.setitem(railradar._quota, "remaining", None)


@respx.mock
async def test_updates_times_and_days_and_caches(key):
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=record(["mon", "wed"]),
                                                            headers={"x-ratelimit-remaining-month": "480"}))
    o = opts()
    warnings = await railradar.verify_options(o, dt.date(2026, 12, 14))  # a Monday
    leg = o[0].legs[0]
    assert (leg.depart, leg.duration_min, leg.operator) == ("17:00", 932, "12951 Mumbai Rajdhani")
    assert leg.notes.startswith("Arrives 08:32 (+1 day) · classes: 3A") and "runs Mon, Wed" in leg.notes
    assert "2016" not in leg.notes and warnings == [] and railradar._quota["remaining"] == 480
    await railradar.verify_options(opts(), None)
    assert route.call_count == 1  # cached per train number


@respx.mock
async def test_warns_when_not_running_that_day(key):
    respx.get(URL).mock(return_value=httpx.Response(200, json=record(["mon", "wed"])))
    o = opts()
    w = await railradar.verify_options(o, dt.date(2026, 12, 15))  # Tuesday
    assert "doesn't run on Tue 15 Dec" in o[0].legs[0].notes and len(w) == 1


def test_run_days_shift_when_train_reaches_station_next_day():
    c = railradar.check(record(["sun"], dep_day=2, arr_day=2)["data"], "MMCT", "NDLS", dt.date(2026, 12, 14))
    assert c["board_days"] == ["mon"] and c["runs_on_date"] is True


@respx.mock
async def test_missing_train_flagged(key):
    respx.get(URL).mock(return_value=httpx.Response(404, json={"success": False, "error": {"code": "TRAIN_NOT_FOUND"}}))
    o = opts()
    w = await railradar.verify_options(o, None)
    assert "may be discontinued" in o[0].legs[0].notes and w


async def test_no_key_changes_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), "railradar_api_key", None)
    o = opts()
    before = o[0].legs[0].model_copy()
    assert await railradar.verify_options(o, None) == [] and o[0].legs[0] == before


@respx.mock
async def test_reused_number_flagged(key):
    data = record(["mon"])
    data["data"]["train"]["name"] = "Varanasi SF Express"
    data["data"]["route"][0]["station"]["code"] = "SBIB"
    respx.get(URL).mock(return_value=httpx.Response(200, json=data))
    o = opts()
    w = await railradar.verify_options(o, None)
    assert "number now used by Varanasi SF Express" in o[0].legs[0].notes and o[0].legs[0].operator == "12951 Rajdhani"
    assert w


BETWEEN = {"success": True, "data": {"trains": [
    {"train": {"number": "22457", "name": "Anand Vihar - Dehradoon Vande Bharat Express", "type": "Vande Bharat Express",
               "runDays": ["mon", "tue", "wed", "fri", "sat", "sun"]},
     "from": {"code": "ANVT", "name": "Anand Vihar Terminal", "departure": "17:50", "day": 1},
     "to": {"code": "DDN", "name": "Dehradun", "arrival": "22:35", "day": 1}, "distance": 302.1, "duration": 285},
    {"train": {"number": "14341", "name": "Mussoorie Express", "type": "Mail/Express", "runDays": []},
     "from": {"code": "SSB", "name": "Shakurbasti", "departure": "21:20", "day": 1},
     "to": {"code": "DDN", "name": "Dehradun", "arrival": "09:05", "day": 2}, "distance": 345.6},
]}}


@respx.mock
async def test_between_rows_feed_to_legs(key):
    from mcp_servers.rail import logic as rail_logic

    route = respx.get(f"{railradar.BASE}/trains/between/NDLS/DDN").mock(return_value=httpx.Response(200, json=BETWEEN))
    rows = await railradar.between("NDLS", "DDN", dt.date(2026, 12, 18))
    assert route.calls[0].request.url.params["byCity"] == "true"
    assert route.calls[0].request.url.params["date"] == "2026-12-18"
    assert [r["num"] for r in rows] == ["22457", "14341"]  # fastest first
    assert rows[1]["duration_min"] == 705 and rows[0]["classes"] == "CC,EC"

    class Src:  # stations unknown to the 2016 db: names come from RailRadar
        meta = {"data_as_of": "2016"}

        def get(self, code):
            return None

    legs = rail_logic.to_legs(Src(), rows)
    assert legs[0]["from_place"] == "Anand Vihar Terminal (ANVT)" and legs[0]["approx_km"] == 302
    assert "leaves Mon, Tue, Wed, Fri, Sat, Sun · live timetable (RailRadar)" in legs[0]["notes"] and "2016" not in legs[0]["notes"]
    await railradar.between("NDLS", "DDN", dt.date(2026, 12, 18))
    assert route.call_count == 1  # cached


async def test_between_without_key_is_none():
    assert await railradar.between("NDLS", "DDN") is None


def test_classes_for_types():
    assert railradar.classes_for("New Delhi - Dehradoon Shatabdi Express", "Shatabdi Express") == "CC,EC"
    assert railradar.classes_for("Mumbai Rajdhani", "Rajdhani") == "3A,2A,1A"
    assert railradar.classes_for("Mussoorie Express", "Mail/Express") == "SL,3A,2A"


@respx.mock
async def test_between_uses_boarding_day_and_drops_trains_not_leaving_that_day(key):
    # Hirakud-style train: runs Wed/Sat/Sun from its first station, reaches ours the next day (day 2).
    data = {"success": True, "data": {"trains": [
        {"train": {"number": "20808", "name": "Hirakud Express", "type": "Superfast", "runDays": ["wed", "sat", "sun"]},
         "from": {"code": "NDLS", "name": "New Delhi", "departure": "08:15", "day": 2},
         "to": {"code": "LAR", "name": "Lalitpur", "arrival": "15:18", "day": 2}, "distance": 520}]}}
    respx.get(f"{railradar.BASE}/trains/between/NDLS/LAR").mock(return_value=httpx.Response(200, json=data))
    monday = await railradar.between("NDLS", "LAR", dt.date(2026, 12, 28))  # leaves NDLS Thu, Sun, Mon
    assert monday[0]["board_days"] == ["mon", "thu", "sun"] and "leaves Mon, Thu, Sun" in monday[0]["source_note"]
    assert await railradar.between("NDLS", "LAR", dt.date(2026, 12, 29)) == []  # Tuesday: not leaving
