"""The agentic graph with every tool and model stubbed: parallel subagents, the Reality Critic's one revision,
the stays junk filter, reordering stops, and the Brain proposing a route."""

import asyncio
import datetime as dt
import time

import pytest

from backend.app import llm, planner
from backend.app.graph import graph as G
from backend.app.graph.agents import critic as critic_agent
from backend.app.graph.agents.brain import IntentBrief
from backend.app.graph.agents.scout import ScoutJudgement
from backend.app.graph.agents.stays import StaysJudgement, clean_stays, is_junk
from backend.app.graph.agents.transit import TransitJudgement
from backend.app.models import AiNotes, CostBand, Leg, Mode, RouteOption, Stay, StayKind, TripRequest
from mcp_servers.common.geocode import Place
from mcp_servers.stays import logic as mstays
from tests.test_llm_layer import PLACES, tools  # noqa: F401 — the stubbed-tools fixture

MORE = {"manali": Place("Manali", 32.24, 77.19, "Himachal Pradesh", "IN"),
        "shimla": Place("Shimla", 31.10, 77.17, "Himachal Pradesh", "IN"),
        "jibhi": Place("Jibhi", 31.58, 77.36, "Himachal Pradesh", "IN")}


def opt(label, mode, minutes, pp):
    return RouteOption(label=label, legs=[Leg(mode=mode, from_place="A", to_place="B", duration_min=minutes,
                                              cost=CostBand(low_inr=pp, high_inr=pp))])


async def run(req, **cfg):
    events, thoughts = [], []

    async def emit(step, status, message, label=None):
        events.append((step, status, message))

    async def think(entry):
        thoughts.append(entry)
    state = await G.build_plan_graph().ainvoke(
        {"request": req, "prev_results": {}, "parent": None, "day_overrides": [], "results": {}},
        config={"configurable": {"emit": emit, "think": think, **cfg}, "recursion_limit": 60})
    return state, events, thoughts


@pytest.fixture
def models(monkeypatch):
    """A fake reasoner: answers per agent, records when each call started and ended."""
    monkeypatch.setattr(llm, "available", lambda: True)
    spans: dict[str, list[tuple[float, float]]] = {}
    answers = {IntentBrief: IntentBrief(vibe="quiet hills", thought="Quiet hills, slow pace."),
               ScoutJudgement: ScoutJudgement(), TransitJudgement: TransitJudgement(), StaysJudgement: StaysJudgement(),
               AiNotes: AiNotes(overview="Lovely trip.")}

    async def fake_json(role, messages, model, **kw):
        start = time.perf_counter()
        if model in (ScoutJudgement, TransitJudgement, StaysJudgement):
            await asyncio.sleep(0.15)
        spans.setdefault(model.__name__, []).append((start, time.perf_counter()))
        a = answers.get(model)
        return a(messages) if callable(a) else (a.model_copy(deep=True) if a is not None else model())
    monkeypatch.setattr(llm, "complete_json", fake_json)
    return answers, spans


REQ = TripRequest(origin="Delhi", destination="Mussoorie", start_date=dt.date(2027, 10, 8), days=4, travelers=2,
                  budget_inr=40000, interests=["nature"])


async def test_subagents_run_in_parallel_and_reports_merge(tools, models, monkeypatch):  # noqa: F811
    answers, spans = models
    answers[ScoutJudgement] = ScoutJudgement(rank={"Mussoorie": ["Lal Tibba", "Made Up Fort"]},
                                             warnings=["Kempty Falls gets crowded on weekends", "Taj Mahal is shut"],
                                             thought="Lal Tibba suits a quiet trip.")
    answers[StaysJudgement] = StaysJudgement(stops={"Mussoorie": [{"name": "Pine Homestay", "why": "quiet, pine views"}]})
    two = lambda: [opt("Cheapest", Mode.bus, 420, 800), opt("Fastest", Mode.train, 300, 1100)]  # noqa: E731
    monkeypatch.setattr(planner, "transport_options", lambda *a, **k: asyncio.sleep(0, two()))
    found = [Stay(name=n, kind=StayKind.guest_house, price_per_night=CostBand(low_inr=1200, high_inr=2000))
             for n in ("Hill Inn", "Doon Boys Hostel", "Cedar Lodge", "Mall Road Hotel")]
    found.append(Stay(name="Pine Homestay", kind=StayKind.homestay, price_per_night=CostBand(low_inr=1500, high_inr=2500)))
    monkeypatch.setattr(mstays, "find_stays", lambda *a, **k: asyncio.sleep(0, [s.model_copy() for s in found]))
    state, _, thoughts = await run(REQ)
    (s0, e0), (s1, e1), (s2, e2) = (spans[k][0] for k in ("ScoutJudgement", "TransitJudgement", "StaysJudgement"))
    assert max(s0, s1, s2) < min(e0, e1, e2)  # all three in flight at once
    assert {"scout_report", "transit_report", "stays_report", "intent_brief", "missions"} <= set(state)
    plan = state["plan"]
    assert plan.stops[0].activities[0].name == "Lal Tibba"            # Scout's rank seeds the days
    assert "Kempty Falls gets crowded on weekends" in plan.warnings
    assert "Taj Mahal is shut" not in plan.warnings                    # not in the data → dropped
    assert state["scout_report"]["rank"]["Mussoorie, Uttarakhand"] == ["Lal Tibba"]
    assert plan.stops[0].stays[0].name == "Pine Homestay" and plan.stops[0].stays[0].note == "Quiet, pine views"
    assert "Doon Boys Hostel" not in [s.name for s in plan.stops[0].stays]
    assert all(o.note is None for lg in plan.legs for o in lg.options)  # the model wrote no notes
    assert plan.review and plan.review.status == "approved" and plan.ai.overview == "Lovely trip. Budget check: the typical total of ₹25,200 is within your ₹40,000 budget, with ₹14,800 to spare."
    assert [t["agent"] for t in thoughts][0] == "brain" and {"scout", "transit", "stays", "critic"} <= {t["agent"] for t in thoughts}
    assert len(state["reasoning_log"]) == len(thoughts)


async def test_critic_revises_once_then_approves(tools, models, monkeypatch):  # noqa: F811
    answers, spans = models
    long_ = lambda: [opt("Cheapest", Mode.bus, 660, 2500), opt("Comfort", Mode.train, 660, 4000)]  # noqa: E731
    monkeypatch.setattr(planner, "transport_options", lambda *a, **k: asyncio.sleep(0, long_()))
    answers[TransitJudgement] = TransitJudgement(legs=[{"leg": 0, "choose": 1, "notes": ["cheap", "comfy"]},
                                                       {"leg": 1, "choose": 1, "notes": ["cheap", "comfy"]}])
    req = REQ.model_copy(update={"days": 2, "budget_inr": 20000})
    state, _, thoughts = await run(req)
    plan = state["plan"]
    assert state["revision_count"] == 1
    assert [t["agent"] for t in thoughts].count("critic") == 2
    assert all(lg.chosen == 0 for lg in plan.legs)                      # budget fix: cheapest everywhere
    assert "Evening: rest after the long journey" in plan.days[0].items  # fatigue fix: 11h on the bus, no evening out
    assert not any(i.startswith("Evening:") and "rest" not in i for i in plan.days[0].items)
    assert plan.review.status == "revised"
    fixed = {i.kind for i in plan.review.issues if i.fixed}
    assert {"budget", "fatigue"} <= fixed
    assert len(spans["AiNotes"]) == 1                                   # narrated once, after the final verdict


async def test_critic_loop_is_capped_at_one(tools, models, monkeypatch):  # noqa: F811
    stubborn = [{"kind": "stay", "severity": "critical", "message": "still bad", "target": "x",
                 "fix": {"action": "avoid_stay", "name": "Nope"}}]
    monkeypatch.setattr(critic_agent, "review", lambda plan, state: [dict(i) for i in stubborn])
    state, _, thoughts = await run(REQ)
    assert state["revision_count"] == 1 and [t["agent"] for t in thoughts].count("critic") == 2
    assert state["plan"].review.status == "revised" and not state["plan"].review.issues[0].fixed


def test_stays_junk_filter():
    raw = [Stay(name=n, kind=StayKind.hotel) for n in (
        "XYZ Engineering College Boys Hostel", "City Hospital", "Sharma PG for Girls", "State Bank of India",
        "Hotel Snow View", "hotel snow view", "Zostel Manali", "मनाली होटल", "PWD Rest House", "Johnson Lodge & Spa")]
    kept, dropped = clean_stays(raw)
    assert [s.name for s in kept] == ["Hotel Snow View", "Zostel Manali", "Johnson Lodge & Spa"]
    assert "XYZ Engineering College Boys Hostel" in dropped and "hotel snow view" in dropped
    assert not is_junk("Dharamshala Heritage Homestay") and is_junk("Govt Staff Quarters")


async def test_critic_reorders_backtracking_stops_and_fetches_only_new_legs(tools, models, monkeypatch):  # noqa: F811
    places = {**PLACES, **MORE}

    async def geocode(name, *_):
        return places[name.split(",")[0].strip().lower()]
    monkeypatch.setattr(G, "geocode", geocode)
    seen: list[tuple[str, str]] = []

    async def legs(o, op, d, dp, n, reverse=False, on=None, month=None):
        seen.append((op.name, dp.name))
        return [opt("Cheapest", Mode.bus, 300, 700)]
    monkeypatch.setattr(planner, "transport_options", legs)
    req = TripRequest(origin="Delhi", stops=[{"place": "Manali"}, {"place": "Rishikesh"}, {"place": "Shimla"}],
                      start_date=dt.date(2027, 10, 8), days=7, travelers=2)
    state, _, _ = await run(req)
    names = [s.name.split(",")[0] for s in state["plan"].stops]
    assert names != ["Manali", "Rishikesh", "Shimla"]
    order = planner.best_order(PLACES["delhi"], [MORE["manali"], PLACES["rishikesh"], MORE["shimla"]])
    assert names == [["Manali", "Rishikesh", "Shimla"][i] for i in order]
    assert len(seen) == len(set(seen))                                 # no leg fetched twice
    assert state["plan"].review.status == "revised"
    assert any(i.kind == "geo" and i.fixed for i in state["plan"].review.issues)
    assert [s.place.split(",")[0] for s in state["plan"].request.stops] == names


async def test_brain_proposes_a_route_when_none_given(tools, models, monkeypatch):  # noqa: F811
    answers, _ = models
    places = {**PLACES, **MORE}

    async def geocode(name, *_):
        key = name.split(",")[0].strip().lower()
        if key not in places:
            raise ValueError(f"Could not find {name}")
        return places[key]
    monkeypatch.setattr(G, "geocode", geocode)
    answers[IntentBrief] = IntentBrief(vibe="quiet valleys", route=["Jibhi", "Atlantis"], thought="Quiet valleys.")
    req = TripRequest(origin="Delhi", start_date=dt.date(2027, 10, 8), days=4, travelers=2,
                      description="somewhere quiet in the hills, hate crowds")
    state, events, _ = await run(req)
    assert [s.name for s in state["plan"].stops] == ["Jibhi, Himachal Pradesh"]   # Atlantis couldn't be placed
    assert any(s == "destination" and "Suggested Jibhi" in m for s, _, m in events)
    assert state["intent_brief"]["vibe"] == "quiet valleys"
    from backend.app.graph.agents import refine
    from backend.app.models import RefinePatch
    edited = refine.apply_patch(state["plan"].request, RefinePatch(summary="5 days", request_changes={"days": 5}))
    assert [s.place for s in edited.stops] == ["Jibhi"]  # an edit keeps the proposed route


async def test_checkpoint_round_trip(tools, models, tmp_path):  # noqa: F811
    import warnings

    from backend.app.graph import memory
    from backend.app.models import TripPlan

    await memory.open_checkpointer(tmp_path / "agent_checkpoints.sqlite")
    try:
        events = []

        async def emit(*a, **k):
            events.append(a)
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # e.g. msgpack refusing to load an unregistered type
            plan, _ = await G.run_plan(REQ, emit, thread_id="abc123")
            state = await memory.recall("abc123")
        assert state and isinstance(state["plan"], TripPlan) and state["plan"].destination == plan.destination
        assert state["stop_ps"][0].label == "Mussoorie, Uttarakhand" and state["intent_brief"]["vibe"] == "quiet hills"
        assert {"scout_report", "transit_report", "stays_report", "reasoning_log"} <= set(state)
        assert "quiet hills" in memory.agent_notes(state)
        assert await memory.recall("nope00") is None
        rows = await (await memory._conn.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id='abc123'")).fetchone()
        assert rows[0] == 1  # durability="exit": one checkpoint per plan
        jm = await (await memory._conn.execute("PRAGMA journal_mode")).fetchone()
        assert jm[0] == "wal"
    finally:
        await memory.close_checkpointer()
    plan2, _ = await G.run_plan(REQ, emit, thread_id="xyz")  # memory off: still plans
    assert plan2.days


async def test_asked_for_flight_home_beats_cost_and_the_critic(tools, models, monkeypatch):  # noqa: F811
    from backend.app.graph.agents import refine
    from backend.app.models import RefinePatch

    answers, _ = models
    two = lambda: [opt("Cheapest", Mode.bus, 300, 800), opt("Fastest", Mode.flight, 120, 9000)]
    monkeypatch.setattr(planner, "transport_options", lambda *a, **k: asyncio.sleep(0, two()))
    answers[TransitJudgement] = TransitJudgement(legs=[{"leg": 0, "choose": 1}], thought="I chose to fly both ways.")
    req = refine.apply_patch(REQ, RefinePatch(summary="fly back", route_prefs=[{"leg": "return", "mode": "flight"}]))
    state, _, thoughts = await run(req)
    assert [lg.pick.label for lg in state["plan"].legs] == ["Cheapest", "Fastest"]  # over budget, still their call
    from backend.app.digest import plan_digest
    assert plan_digest(state["plan"]).count("[IN THE PLAN] Fastest") == 1  # the summary and chat know the real route
    said = next(t["thought"] for t in thoughts if t["agent"] == "transit")
    assert "fly both ways" not in said and "Fastest" in said  # never claims a pick that was overruled
    assert refine.apply_patch(req, RefinePatch(summary="5 days", request_changes={"days": 5})).route_prefs == req.route_prefs

    trains = refine.apply_patch(REQ, RefinePatch(summary="train", route_prefs=[{"leg": "all", "mode": "train"}]))
    state, _, _ = await run(trains)
    assert sum("You asked for a train" in w for w in state["plan"].warnings) == 2
