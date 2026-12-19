"""Commit-1 foundations of the agentic graph: checkpoint-safe state, backward-compatible plans, never-raising tools."""

import asyncio

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from backend.app.graph import tools
from backend.app.models import CostBand, Leg, Mode, RouteOption, TravelLeg, TripPlan, TripRequest
from mcp_servers.common.geocode import Place


def test_place_keeps_positional_constructor_and_label():
    p = Place("Jibhi", 31.58, 77.36, "Himachal Pradesh", "IN")
    assert p.label == "Jibhi, Himachal Pradesh"
    assert Place(name="Leh", lat=34.1, lon=77.6).label == "Leh"
    assert Place(**p.model_dump()) == p


def test_state_values_survive_the_checkpoint_serializer():
    serde = JsonPlusSerializer()
    state = {
        "origin_p": Place("Delhi", 28.6, 77.2, "Delhi", "IN"),
        "stop_ps": [Place("Jibhi", 31.58, 77.36, "Himachal Pradesh", "IN")],
        "request": TripRequest(origin="Delhi", destination="Jibhi", days=4, travelers=2),
        "intent_brief": {"vibe": "quiet", "dealbreakers": ["overnight buses"]},
        "critic_feedback": [{"kind": "budget", "severity": "critical", "message": "over by ₹4,000"}],
        "revision_count": 1,
        "reasoning_log": [{"agent": "brain", "thought": "Quiet valleys, not Manali"}],
    }
    back = serde.loads_typed(serde.dumps_typed(state))
    assert back["origin_p"] == state["origin_p"] and back["stop_ps"][0].label == "Jibhi, Himachal Pradesh"
    assert back["request"] == state["request"]
    assert back["intent_brief"] == state["intent_brief"] and back["reasoning_log"] == state["reasoning_log"]


def _opt(label: str, low: int) -> RouteOption:
    return RouteOption(label=label, legs=[Leg(mode=Mode.bus, from_place="A", to_place="B", duration_min=300,
                                              cost=CostBand(low_inr=low, high_inr=low + 100))])


def test_travel_leg_pick_uses_chosen_option_and_falls_back_to_first():
    leg = TravelLeg(from_name="A", to_name="B", options=[_opt("Cheapest", 500), _opt("Fastest", 900)])
    assert leg.pick.label == "Cheapest"
    assert leg.model_copy(update={"chosen": 1}).pick.label == "Fastest"
    assert leg.model_copy(update={"chosen": 7}).pick.label == "Cheapest"
    assert TravelLeg(from_name="A", to_name="B").pick is None


def test_saved_plan_without_agent_fields_still_loads():
    old = {"request": {"origin": "Delhi", "destination": "Jibhi", "days": 4, "travelers": 2},
           "destination": "Jibhi, Himachal Pradesh",
           "legs": [{"from_name": "Delhi", "to_name": "Jibhi", "options": []}]}
    plan = TripPlan.model_validate(old)
    assert plan.review is None and plan.legs[0].chosen == 0 and plan.request.traveler_dna is None


def test_tools_never_raise(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(tools.research, "reddit_insights", boom)
    out = asyncio.run(tools.search_reddit_insights("Jibhi"))
    assert out == {"ok": False, "error": "RuntimeError: upstream down"}
    assert set(tools.TOOLS) >= {"resolve_indian_place", "get_season_and_weather", "search_trains_and_transit",
                                "estimate_flight_option", "get_road_leg", "search_places_and_activities",
                                "search_stays_raw", "search_reddit_insights"}


def test_tool_results_are_plain_json(monkeypatch):
    async def fake_resolve(name, context=None):
        return Place("Jibhi", 31.58, 77.36, "Himachal Pradesh", "IN"), name

    monkeypatch.setattr(tools.places, "resolve", fake_resolve)
    out = asyncio.run(tools.resolve_indian_place("jibhi"))
    assert out["ok"] and out["label"] == "Jibhi, Himachal Pradesh"
    assert out["place"] == {"name": "Jibhi", "lat": 31.58, "lon": 77.36, "state": "Himachal Pradesh", "country_code": "IN",
                            "region": None}
