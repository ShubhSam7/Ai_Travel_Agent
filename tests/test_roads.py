"""A trip that can't be made by road the way it was asked for is refused by code, with the reason and what would work.
Every other trip, and every road trip that can be driven, goes on as before."""

import datetime as dt

import pytest

from backend.app import planner, roads
from backend.app.graph.agents.refine import apply_patch
from backend.app.models import Mode, RefinePatch, TripBrief, TripRequest
from backend.app.regions import Region
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo
from tests.test_agents import models, opt, run  # noqa: F401
from tests.test_llm_layer import tools  # noqa: F401

HOME, THERE = Place("Delhi", 28.6, 77.2, "Delhi", "IN"), Place("Mussoorie", 30.45, 78.07, "Uttarakhand", "IN")


def ask(words, origin="Chennai", region="Ladakh", **kw):
    brief = TripBrief(region=Region(name=region, states=[region])) if region else None
    return TripRequest(origin=origin, description=words, brief=brief, **kw)


@pytest.mark.parametrize("words", [
    "Ladakh road trip by car from Chennai, 3 days", "Chennai se Ladakh gaadi se, 3 din", "We want to drive from Chennai to Ladakh",
    "driving all the way to Ladakh in our own car", "road trip from Chennai to Leh", "Leh by bike, no flights please",
    "चेन्नई से लद्दाख गाड़ी से जाना है", "by our own car · Travel style: Budget. Trains, shared rides and simple homestays."])
def test_asking_for_the_road(words):
    assert roads.wanted(ask(words))


@pytest.mark.parametrize("words", [
    "Ladakh road trip, 7 days", "fly to Leh, then see Ladakh by car", "Ladakh, but not by car", "Ladakh, gaadi se nahi", "explore Ladakh by car", "",
    "we don't want to drive from Chennai to Ladakh", "Ladakh, no long drives", "train to Jammu and then by road", "a stay by the road, tea gardens, a drive to a waterfall"])
def test_not_asking_for_the_road(words):
    assert not roads.wanted(ask(words))


def test_the_chat_has_the_last_word():
    req = ask("Ladakh by car from Chennai", days=3)
    assert not roads.wanted(apply_patch(req, RefinePatch(summary="fly", route_prefs=[{"leg": "all", "mode": "flight"}])))
    assert roads.wanted(apply_patch(ask("Ladakh"), RefinePatch(summary="cab", route_prefs=[{"leg": "all", "mode": Mode.cab}])))
    assert not roads.wanted(apply_patch(ask("Ladakh"), RefinePatch(summary="cab back", route_prefs=[{"leg": "return", "mode": Mode.cab}])))


def drive(monkeypatch, hours, km, closed=None):
    async def road(a, b, month=None):
        return {"drive_hours": hours, "distance_km": km, "closed": closed}
    monkeypatch.setattr(geo, "road_route", road)


async def why(days, month=7, stops=(THERE,), words="by car from Delhi"):
    req = ask(words, origin="Delhi", region=None, days=days)
    return await roads.cannot(req, HOME, list(stops), [max(days - 1, 0)], month)


async def test_the_days_a_drive_needs(monkeypatch):
    drive(monkeypatch, 44, 3100)
    got = await why(3)
    assert got["days"] == 8 and got["why"] == ("Not possible by road in 3 days: the drive there and back is about 6,200 km, around 88 hours at the wheel, "
                                               "so it needs at least 8 days")
    assert await why(7) and await why(8) is None
    assert await why(3, words="Mussoorie please") is None  # nobody asked for the road: the real journeys decide


async def test_an_ordinary_road_trip_is_never_refused(monkeypatch):
    drive(monkeypatch, 13, 860)
    assert await why(4) is None
    drive(monkeypatch, 1.5, 65)
    assert await why(1) is None


async def test_a_shut_road_and_an_island(monkeypatch):
    drive(monkeypatch, 15, 930, "Baralacha La and Zoji La")
    got = await why(12, month=1)
    assert got["why"] == "Not possible by road in January: Baralacha La and Zoji La are usually shut, and no other open road is known"
    got = await why(2, month=1)
    assert "in 2 days" in got["why"] and got["why"].endswith("Baralacha La and Zoji La are also usually shut in January")
    assert "no road to Port Blair" in (await why(9, stops=[Place("Port Blair", 11.6, 92.7, "Andaman and Nicobar", "IN")]))["why"]


async def test_a_failing_road_lookup_does_not_sink_the_plan(monkeypatch):
    async def down(*a, **k):
        raise RuntimeError("no maps")
    monkeypatch.setattr(geo, "road_route", down)
    assert await why(3) is None


async def plan(monkeypatch, days, month=1, **kw):
    ways = [opt("Cheapest", Mode.train, 600, 900), opt("Fastest", Mode.flight, 240, 6000)]

    async def options(*a, **k):
        return [x.model_copy(deep=True) for x in ways]
    monkeypatch.setattr(planner, "transport_options", options)
    req = TripRequest(origin="Delhi", destination="Mussoorie", start_date=dt.date(2027, month, 8), days=days, travelers=2, description="by car from Delhi", **kw)
    state, _, thoughts = await run(req)
    return state["plan"], thoughts


async def test_the_whole_plan_says_why_and_what_would_work(tools, models, monkeypatch):  # noqa: F811
    drive(monkeypatch, 44, 3100, "Baralacha La and Zoji La")
    p, thoughts = await plan(monkeypatch, 3)
    assert p.review.status == "blocked" and p.review.summary.startswith("Not possible by road in 3 days")
    assert p.warnings[0] == p.review.summary + "." and p.ai is None  # no summary that looks forward to it
    assert "Not possible by road" in thoughts[0]["thought"]  # said before the research starts
    train, later = p.ideas
    assert train.text == "Take the train instead of driving: that fits your 3 days." and train.ask == "Go by train instead of by road"
    assert later.text == "To drive it, allow at least 8 days and go in May, when the road is usually open." and later.ask is None
    # Doing what the first idea says gives a trip that works.
    p, _ = await plan(monkeypatch, 3, route_prefs=[{"leg": "all", "mode": "train"}])
    assert p.review.status != "blocked" and planner.kind(p.legs[0].pick) == "train" and not any("by road" in w for w in p.warnings)


async def test_a_drive_that_can_be_done_but_was_not_chosen_is_said(tools, models, monkeypatch):  # noqa: F811
    drive(monkeypatch, 5, 290)
    p, _ = await plan(monkeypatch, 4)
    assert p.review.status != "blocked"
    assert any(w.startswith("You asked to go by road, but this plan takes the ") for w in p.warnings)
