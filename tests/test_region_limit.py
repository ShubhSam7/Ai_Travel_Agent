"""A trip stays in the part of India it was asked for. Regression for trip svw6k8: "north east" became Munnar and Udaipur."""

import datetime as dt

import pytest

from backend.app import llm, regions
from backend.app.graph import graph as G
from backend.app.graph.agents.brain import IntentBrief
from backend.app.models import TripRequest
from backend.app.regions import Region
from mcp_servers.common.geocode import Place
from tests.test_agents import models, run  # noqa: F401
from tests.test_llm_layer import tools  # noqa: F401

ASKED = "mera mann hai ek north east ki best trip karne ka apne 3 doston ke saath 8-10 din ki is new year"
MAP = {"lalitpur": Place("Lalitpur", 24.69, 78.41, "Uttar Pradesh", "IN"), "munnar": Place("Munnar", 10.09, 77.06, "Kerala", "IN"),
       "udaipur": Place("Udaipur", 24.58, 73.69, "Rajasthan", "IN"), "goa": Place("Goa", 15.5, 73.8, "Goa", "IN"),
       "shillong": Place("Shillong", 25.57, 91.88, "Meghalaya", "IN"), "cherrapunji": Place("Cherrapunji", 25.27, 91.73, "Meghalaya", "IN")}


def req(text=ASKED):
    return TripRequest(origin="Lalitpur", start_date=dt.date(2027, 1, 1), days=10, travelers=4, description=text)


@pytest.fixture
def placed(monkeypatch):
    async def geocode(name, *_):
        if (k := name.split(",")[0].strip().lower()) not in MAP:
            raise ValueError(f"Could not find {name}")
        return MAP[k]
    monkeypatch.setattr(G, "geocode", geocode)


def route(*stops, region=None):
    return IntentBrief(vibe="waterfalls", route=list(stops), region=region, thought="ok")


def names(state):
    return [s.name.split(",")[0] for s in state["plan"].stops]


async def test_a_route_outside_the_region_goes_back_once_with_the_reason(tools, models, placed):  # noqa: F811
    asked: list[str] = []

    def answer(messages):
        asked.append(messages[-1]["content"])
        return route("Munnar, Kerala", "Udaipur, Rajasthan") if len(asked) == 1 else route("Shillong, Meghalaya", "Cherrapunji, Meghalaya")
    models[0][IntentBrief] = answer
    state, _, _ = await run(req())
    assert names(state) == ["Shillong", "Cherrapunji"] and len(asked) == 2
    assert "outside North East" in asked[1] and "Munnar" in asked[1]
    assert "Kerala" not in asked[0] and "Goa" not in asked[0]  # the season hints don't tempt it out of the region either


async def test_a_stray_stop_is_dropped_and_the_rest_kept(tools, models, placed):  # noqa: F811
    models[0][IntentBrief] = route("Shillong, Meghalaya", "Goa")
    state, _, _ = await run(req())
    assert names(state) == ["Shillong"]


async def test_never_swaps_in_another_region(tools, models, placed):  # noqa: F811
    models[0][IntentBrief] = route("Munnar, Kerala", "Goa")
    with pytest.raises(ValueError, match="inside North East"):
        await run(req())


async def test_says_so_when_the_ai_cannot_read_the_request(tools, models, placed, monkeypatch):  # noqa: F811
    async def down(*a, **k):
        raise RuntimeError("rate limited")
    monkeypatch.setattr(llm, "complete_json", down)
    with pytest.raises(ValueError, match="busy"):
        await run(req("kuch shaant jagah, bheed se door"))


@pytest.mark.parametrize("text,name", [
    (ASKED, "North East"), ("10 days in North-East India", "North East"), ("trip to the Northeast!", "North East"),
    ("पूर्वोत्तर घूमना है", "North East"), ("south india with family", "South India"), ("Jibhi and Shoja, 5 days", None), ("", None)])
def test_region_in_the_travellers_words(text, name):
    assert getattr(regions.in_words(text), "name", None) == name


def test_settle_prefers_what_was_read_but_never_loses_the_words():
    assert len(regions.settle(Region(name="North East", states=["Assam"]), ASKED).states) == 8  # a forgetful model
    assert regions.settle(Region(), ASKED).name == "North East" == regions.settle(None, ASKED).name
    assert regions.settle(Region(name="Meghalaya", states=["Meghalaya"]), ASKED).states == ["Meghalaya"]  # narrower is fine
    wide = Region(name="North East", states=["Sikkim"])
    assert regions.settle(wide, "Sikkim ka plan banao").states == ["Sikkim"]
    assert regions.settle(wide, "Meghalaya in the north east for 5 days").states == ["Meghalaya"]
    assert len(regions.settle(wide, "Assam se north east ghumna hai").states) == 8  # Assam is home here
    assert regions.settle(Region(name="Rajasthan"), "royal forts").states == ["Rajasthan"]
    assert regions.settle(Region(name="Narnia", states=["Narnia"]), "a quiet week") is None


def test_holds_needs_a_known_state():
    ne = regions.in_words("north east")
    assert ne.holds(MAP["shillong"]) and not ne.holds(MAP["udaipur"])
    assert ne.holds(Place("Mawlynnong", 25.2, 91.9, None, "IN"), "Mawlynnong, Meghalaya") and not ne.holds(Place("X", 1, 2, None, "IN"), "X")
