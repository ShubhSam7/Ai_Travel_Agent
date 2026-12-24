"""Every leg is searched for the day the plan really travels on, also when a long journey pushes the later ones back."""

import datetime as dt

import httpx
import respx

from backend.app import planner
from backend.app.graph import graph as G
from backend.app.graph.agents.research import leg_date
from backend.app.graph.agents.transit import TransitJudgement
from backend.app.models import Mode, TripRequest
from mcp_servers.rail import railradar
from tests.test_agents import MORE, models, opt, run  # noqa: F401
from tests.test_llm_layer import PLACES, tools  # noqa: F401
from tests.test_railradar import key, opts, record  # noqa: F401
from tests.test_route_edits import DEL, LAL, SAN

DAY = dt.timedelta(days=1)


def long_way():
    """40 hours on the road from the evening: there on the third day, so nobody leaves before the fourth."""
    o = opt("Cheapest", Mode.bus, 40 * 60, 900)
    o.legs[0].depart = "20:00"
    return o


def search(monkeypatch, answer):
    """Stub the travel search; returns the (from, to, date) of every call."""
    asked = []

    async def options(o, op, d, dp, n, reverse=False, on=None, month=None):
        asked.append((op.name, dp.name, on))
        return answer(op.name, dp.name, on)
    monkeypatch.setattr(planner, "transport_options", options)
    return asked


async def test_the_way_back_is_searched_for_the_day_the_plan_leaves(tools, models, monkeypatch):  # noqa: F811
    asked = search(monkeypatch, lambda a, b, on: [long_way() if a == "Delhi" else opt("Cheapest", Mode.bus, 600, 900)])
    start = dt.date(2027, 1, 4)
    state, events, _ = await run(TripRequest(origin="Delhi", stops=[{"place": "Mussoorie", "nights": 2}], start_date=start, travelers=2))
    back = state["plan"].legs[1]
    assert back.date == dt.date(2027, 1, 7)                       # not 6 Jan, which the nights alone would give
    assert asked[-1] == ("Mussoorie", "Delhi", back.date) and back.options
    assert [a for a in asked if a[0] == "Delhi"] == [("Delhi", "Mussoorie", start)]  # the way there isn't searched again
    assert [s for k, s, _ in events if k == "budget"].count("done") == 1


async def test_no_train_is_kept_from_a_day_the_plan_does_not_travel_on(tools, models, monkeypatch):  # noqa: F811
    """The train home only runs on the day first searched: it must be gone from the plan, and so must its pick."""
    models[0][TransitJudgement] = TransitJudgement(legs=[{"leg": 1, "choose": 1, "notes": ["", "the good train"]}])

    def answer(a, b, on):
        if a == "Delhi":
            return [long_way()]
        return [opt("Cheapest", Mode.bus, 600, 900), *([opt("Fastest", Mode.train, 300, 1000)] if on.day == 6 else [])]
    search(monkeypatch, answer)
    state, _, _ = await run(TripRequest(origin="Delhi", stops=[{"place": "Mussoorie", "nights": 2}],
                                        start_date=dt.date(2027, 1, 4), travelers=2))
    back = state["plan"].legs[1]
    assert [o.legs[0].mode for o in back.options] == [Mode.bus] and back.pick.legs[0].mode is Mode.bus


async def test_every_leg_of_a_longer_trip_settles_on_its_real_day(tools, models, monkeypatch):  # noqa: F811
    places = {**PLACES, **MORE}

    async def geocode(name, *_):
        return places[name.split(",")[0].strip().lower()]
    monkeypatch.setattr(G, "geocode", geocode)
    asked = search(monkeypatch, lambda a, b, on: [opt("Cheapest", Mode.bus, 45 * 60, 900)])
    state, _, _ = await run(TripRequest(origin="Delhi", stops=[{"place": n, "nights": 2} for n in ("Shimla", "Jibhi", "Manali")],
                                        start_date=dt.date(2027, 10, 8), travelers=2))
    plan = state["plan"]
    for i, leg in enumerate(plan.legs):
        assert leg.date == leg_date(state, i)
        assert any(on == leg.date and b in leg.to_name for _, b, on in asked)
    assert plan.legs[-1].date > dt.date(2027, 10, 8) + 6 * DAY
    assert not any("couldn't confirm" in w for w in plan.warnings)


async def test_a_day_that_never_settles_ends_with_a_warning(tools, models, monkeypatch):  # noqa: F811
    search(monkeypatch, lambda a, b, on: [opt("Cheapest", Mode.bus, 600, 900)])
    monkeypatch.setattr(G, "leg_date", lambda state, i: dt.date(2000, 1, 1) if i == 1 else leg_date(state, i))
    state, _, _ = await run(TripRequest(origin="Delhi", stops=[{"place": "Mussoorie", "nights": 2}],
                                        start_date=dt.date(2027, 1, 4), travelers=2))
    assert any("couldn't confirm it for that day" in w for w in state["plan"].warnings)


async def test_a_flexible_trip_is_searched_once(tools, models, monkeypatch):  # noqa: F811
    asked = search(monkeypatch, lambda a, b, on: [long_way()])
    await run(TripRequest(origin="Delhi", stops=[{"place": "Mussoorie", "nights": 2}], month=1, travelers=2))
    assert len(asked) == 2 and {on for *_, on in asked} == {None}


async def test_the_second_half_of_an_asked_for_route_uses_its_own_day(monkeypatch):
    def answer(a, b, on):
        o = opt("x", Mode.train, 540, 500)
        o.legs[0].depart = "20:40" if b == "Delhi" else "05:00"  # in at 05:40, after the 05:00 has left
        return [o]
    asked = search(monkeypatch, answer)
    start = dt.date(2027, 2, 10)
    await planner.via_route("Lalitpur", LAL, "Delhi", DEL, "Sangla", SAN, Mode.train, Mode.train, 3, start)
    assert [on for *_, on in asked] == [start, start + DAY, start + 2 * DAY]


@respx.mock
async def test_a_second_train_is_checked_for_the_day_it_leaves(key):  # noqa: F811
    respx.get(f"{railradar.BASE}/trains/12951").mock(return_value=httpx.Response(200, json=record(["tue"])))
    o = opts()  # one train, put after an overnight train that sets out on Monday
    first = o[0].legs[0].model_copy(update={"operator": None, "depart": "20:40", "duration_min": 540})
    o[0].legs.insert(0, first)
    assert await railradar.verify_options(o, dt.date(2026, 12, 14)) == []
    assert "doesn't run" not in o[0].legs[1].notes
    o = opts()
    o[0].legs.insert(0, first)
    assert "Wed 16 Dec" in (await railradar.verify_options(o, dt.date(2026, 12, 15)))[0]
