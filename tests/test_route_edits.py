"""Chat edits about the journey itself: "train to Delhi, then a cab to Sangla" must become that journey, or say it couldn't.
Regression for trip z7n2h2, where it said "New version ready" and changed nothing but the budget and pace."""

import datetime as dt

from backend.app import planner
from backend.app.graph.agents import refine
from backend.app.graph.agents.transit import apply_prefs
from backend.app.models import CostBand, DayPlan, Leg, Mode, RefinePatch, RoutePref, RouteOption, TripRequestDraft
from mcp_servers.common.geocode import Place
from tests.test_llm_layer import REQ, no_llm, recorder, tools  # noqa: F401

LAL, DEL, SAN = (Place("Lalitpur", 24.69, 78.41, "Uttar Pradesh", "IN"), Place("Delhi", 28.6, 77.2, "Delhi", "IN"),
                 Place("Sangla", 31.43, 78.27, "Himachal Pradesh", "IN"))


def opt(*legs):
    return RouteOption(label="x", legs=[Leg(mode=m, from_place="A", to_place="B", duration_min=h * 60, cost=CostBand(low_inr=500, high_inr=500)) for m, h in legs])


async def test_the_journey_asked_for_is_built(monkeypatch):
    asked = []

    async def options(a, ap, b, bp, n, reverse=False, on=None, month=None):
        asked.append((ap.name, bp.name, on))
        if bp is DEL:
            return [opt((Mode.bus, 12)), opt((Mode.train, 9)), opt((Mode.train, 14))]
        return [opt((Mode.bus, 13)), opt((Mode.cab, 11))]
    monkeypatch.setattr(planner, "transport_options", options)
    r = await planner.via_route("Lalitpur", LAL, "Delhi", DEL, "Sangla", SAN, Mode.train, Mode.cab, 3, dt.date(2027, 2, 10))
    assert [x.mode for x in r.legs] == [Mode.train, Mode.cab] and r.via == "Delhi" and planner.total_minutes(r) == 20 * 60
    monkeypatch.setattr(planner, "transport_options", lambda *a, **k: options(*a, **k) if a[3] is not DEL else _with_ride())
    r = await planner.via_route("Lalitpur", LAL, "Delhi", DEL, "Sangla", SAN, Mode.train, Mode.cab, 3)
    assert [x.mode for x in r.legs] == [Mode.train, Mode.cab] and planner.total_minutes(r) == 21 * 60  # station ride folded in
    assert asked[1][2] == dt.date(2027, 2, 10)  # a 9 h train arrives the same day
    assert await planner.via_route("Lalitpur", LAL, "Delhi", DEL, "Sangla", SAN, Mode.flight, Mode.cab, 3) is None


async def _with_ride():
    return [opt((Mode.train, 9), (Mode.cab, 1))]


def leg(*opts):
    return {"from": "Lalitpur", "to": "Sangla", "choose": 0, "options": [
        {"label": label, "modes": modes, "group_cost": 1000, **({"via": via} if via else {})} for label, modes, via in opts]}


def test_a_route_via_a_town_is_chosen_or_reported():
    legs = [leg(("Cheapest", "train+bus", None), ("Via Dehradun", "bus+flight+bus", "Dehradun"), ("Via Delhi", "train+cab", "Delhi"))]
    apply_prefs(legs, [RoutePref(leg="outbound", mode=Mode.train, via="Delhi, Delhi", then=Mode.cab)])
    assert legs[0]["choose"] == 2 and legs[0]["forced"] and legs[0]["unmet"] is None
    legs = [leg(("Cheapest", "train+bus", None))]
    apply_prefs(legs, [RoutePref(leg="outbound", mode=Mode.train, via="Delhi", then=Mode.cab)])
    assert legs[0]["unmet"] == "route via Delhi (train, then cab)" and not legs[0]["forced"]


def test_an_edit_changes_only_what_was_asked():
    class Plan:  # only the days matter here
        days = [DayPlan(day=1, title="Travel to Sangla", items=[]), DayPlan(day=2, title="Sangla", items=[]),
                DayPlan(day=3, title="Travel home", items=[])]
    patch = RefinePatch(summary="x", request_changes=TripRequestDraft(budget_inr=13425, pace="relaxed"),
                        route_prefs=[RoutePref(leg="outbound", mode=Mode.train, via="Delhi", then=Mode.cab)],
                        day_overrides=[{"day": 1, "title": "Travel", "items": ["Train to Delhi"]}, {"day": 2, "title": "Sangla", "items": ["Kamru Fort"]}])
    out = refine.only_what_was_asked(patch, Plan, "lalitpur to delhi train and then from delhi cab to sangla")
    assert out.request_changes.budget_inr is None and out.request_changes.pace is None
    assert [d.day for d in out.day_overrides] == [2]
    kept = refine.only_what_was_asked(RefinePatch(summary="x", request_changes=TripRequestDraft(budget_inr=30000)), Plan, "keep it under 30k")
    assert kept.request_changes.budget_inr == 30000


async def test_a_change_happens_even_when_the_chat_forgets_to_make_it(tools, no_llm, monkeypatch):  # noqa: F811
    """Live on z7n2h2: the chat said "your itinerary now has a Lalitpur → Delhi train" and called nothing."""
    from backend.app import llm
    from backend.app.graph.agents import chat

    async def talk(*a, **k):
        yield {"type": "message", "message": {"role": "assistant", "content": "Got it, your itinerary now has a train to Delhi."}, "tool_calls": []}

    async def patch(plan, words, said=None):
        return RefinePatch(summary="Train to Delhi, then a cab to Sangla", route_prefs=[RoutePref(leg="outbound", mode=Mode.train, via="Delhi", then=Mode.cab)])
    monkeypatch.setattr(llm, "stream", talk)
    monkeypatch.setattr(chat, "make_patch", patch)
    plan, _ = await planner.plan_trip(REQ, recorder()[1])
    evs = [e async for e in chat.chat_turn(plan, [], "lalitpur to delhi train and then from delhi cab to sangla", "")]
    assert [e["type"] for e in evs] == ["proposal", "done"] and evs[0]["patch"]["route_prefs"][0]["via"] == "Delhi"
    assert evs[1]["content"].startswith("Train to Delhi, then a cab to Sangla. Planning")

    async def nothing(plan, words, said=None):
        return RefinePatch(summary="nothing")
    monkeypatch.setattr(chat, "make_patch", nothing)
    evs = [e async for e in chat.chat_turn(plan, [], "lalitpur to delhi train please", "")]
    assert [e["type"] for e in evs] == ["done"] and evs[0]["content"].startswith("I haven't changed the plan")


def test_questions_are_not_changes():
    from backend.app.graph.agents.chat import asks_change, claims_change
    assert asks_change("drop Chitkul") and asks_change("delhi se cab kar do") and asks_change("lalitpur to delhi train and then cab")
    assert not asks_change("is there a train to Delhi?") and not asks_change("kya Sangla me snow hogi")
    assert claims_change("I've switched you to a flight") and not claims_change("Sangla is lovely in February.")



def test_the_budget_can_be_removed():
    """ "No budget limit" used to be impossible: a change could set a budget but never take one away."""
    from backend.app.graph.agents.chat import is_empty

    class Plan:
        days = [DayPlan(day=1, title="Mussoorie", items=[])]
    patch = refine.only_what_was_asked(RefinePatch(summary="x", clear=["budget_inr"]), Plan, "remove my budget")
    assert patch.clear == ["budget_inr"] and not is_empty(patch)
    assert REQ.budget_inr and refine.apply_patch(REQ, patch).budget_inr is None
    assert refine.apply_patch(REQ, RefinePatch(summary="x", request_changes=TripRequestDraft(budget_inr=0))).budget_inr is None
    assert refine.apply_patch(REQ, RefinePatch(summary="x")).budget_inr == REQ.budget_inr  # nothing said, nothing lost
    unasked = refine.only_what_was_asked(RefinePatch(summary="x", clear=["budget_inr"]), Plan, "train to delhi")
    assert unasked.clear == [] and is_empty(unasked)
