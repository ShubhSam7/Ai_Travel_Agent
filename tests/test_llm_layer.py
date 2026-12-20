"""The LLM layer with every tool and model stubbed: graph, narrator, intake, refine, chat."""

import datetime as dt
from collections import Counter

import pytest

from backend.app import digest, llm, planner
from backend.app.graph import graph as G
from backend.app.graph.agents import chat, intake, narrator, refine
from backend.app.graph.agents.research import dump_results, load_results
from backend.app.models import (
    Activity, AiNotes, ChatMessage, CostBand, DayNote, DayOverride, Insight, InsightType, IntakeQuestion, IntakeResult, Leg,
    MetroInfo, Mode, RefinePatch, RouteOption, SeasonVerdict, Stay, StayKind, StopRequest, Tip, TripRequest, TripRequestDraft,
)
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo
from mcp_servers.research import logic as research
from mcp_servers.stays import logic as stays
from mcp_servers.weather import logic as weather

PLACES = {"delhi": Place("Delhi", 28.6, 77.2, "Delhi", "IN"), "mussoorie": Place("Mussoorie", 30.45, 78.07, "Uttarakhand", "IN"),
          "rishikesh": Place("Rishikesh", 30.09, 78.27, "Uttarakhand", "IN")}


@pytest.fixture
def tools(monkeypatch):
    calls: Counter = Counter()

    async def geocode(name, *_):
        return PLACES[name.split(",")[0].strip().lower()]

    def stub(kind, value):
        async def f(*a, **k):
            calls[kind] += 1
            return value() if callable(value) else value
        return f

    route = lambda: [RouteOption(label="Cheapest", legs=[Leg(mode=Mode.bus, from_place="A", to_place="B",  # noqa: E731
                                                            cost=CostBand(low_inr=800, high_inr=1200))])]
    monkeypatch.setattr(G, "geocode", geocode)
    monkeypatch.setattr(planner, "transport_options", stub("leg", route))
    monkeypatch.setattr(weather, "month_normals", stub("season", None))
    monkeypatch.setattr(geo, "nearby_attractions", stub("acts", lambda: [
        Activity(name="Kempty Falls", category="nature", lat=30.4, lon=78.0, distance_km=12.0),
        Activity(name="Lal Tibba", category="sightseeing", lat=30.46, lon=78.09, distance_km=2.0)]))
    monkeypatch.setattr(research, "activity_web", stub("web", []))
    monkeypatch.setattr(stays, "find_stays", stub("stays", lambda: [
        Stay(name="Pine Homestay", kind=StayKind.homestay, price_per_night=CostBand(low_inr=1500, high_inr=2500))]))
    monkeypatch.setattr(geo, "destination_guide", stub("guide", {"title": "Mussoorie", "url": "https://wv/m", "sections": {}}))
    monkeypatch.setattr(geo, "metro_info", stub("metro", lambda: MetroInfo(city="x", has_metro=False)))
    monkeypatch.setattr(research, "social_insights", stub("social", {"reddit": [
        Insight(type=InsightType.tip, text="Go to Lal Tibba at sunrise", source_url="https://reddit.com/r/x/1", source="reddit")]}))
    monkeypatch.setattr(planner, "_group_trips", stub("groups", []))
    return calls


@pytest.fixture
def no_llm(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: False)


def recorder():
    events = []

    async def emit(step, status, message, label=None):
        events.append((step, status, message))
    return events, emit


REQ = TripRequest(origin="Delhi", destination="Mussoorie", start_date=dt.date(2027, 10, 8), days=4, travelers=2,
                  budget_inr=40000, interests=["nature"])


async def test_graph_builds_plan_without_llm(tools, no_llm):
    events, emit = recorder()
    plan, extras = await planner.plan_trip(REQ, emit)
    assert plan.stops[0].name == "Mussoorie, Uttarakhand" and plan.stops[0].stay_pick == "Pine Homestay"
    assert len(plan.days) == 4 and plan.ai is None
    assert tools["leg"] == 2 and tools["acts"] == 1
    assert ("budget", "done") in [(s, st) for s, st, _ in events]
    assert not any(s == "ai" for s, _, _ in events)
    total = next(int(m) for s, _, m in events if s == "__meta__")
    assert total == len({s for s, _, _ in events if s != "__meta__"})
    assert "results" in extras and load_results(extras["results"])  # stored for refine


async def test_narrator_failure_keeps_plan(tools, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    async def boom(plan):
        raise RuntimeError("rate limited")
    monkeypatch.setattr(G, "narrate", boom)
    events, emit = recorder()
    plan, _ = await planner.plan_trip(REQ, emit)
    assert plan.days and plan.ai is None
    assert ("ai", "warn") in [(s, st) for s, st, _ in events]


async def test_narrator_output_is_grounded(tools, no_llm, monkeypatch):
    plan, _ = await planner.plan_trip(REQ, recorder()[1])

    async def fake_json(role, messages, model, **kw):
        assert "Kempty Falls" in messages[1]["content"]  # the digest is what the model sees
        return AiNotes(overview="Cool hills.", day_notes=[DayNote(day=1, note="ok"), DayNote(day=99, note="invented")],
                       top_tips=[Tip(text="sunrise", source_url="https://reddit.com/r/x/1"), Tip(text="x", source_url="https://made.up")])
    monkeypatch.setattr(llm, "complete_json", fake_json)
    notes = await narrator.narrate(plan)
    assert [n.day for n in notes.day_notes] == [1]
    assert notes.top_tips[0].source_url == "https://reddit.com/r/x/1" and notes.top_tips[1].source_url is None


async def test_refine_reuses_unchanged_results(tools, no_llm):
    plan, extras = await planner.plan_trip(REQ, recorder()[1])
    first = Counter(tools)
    # cheaper → only the budget-dependent group-trip search runs again
    req2 = refine.apply_patch(plan.request, RefinePatch(summary="cheaper", request_changes=TripRequestDraft(budget_inr=30000)))
    events, emit = recorder()
    plan2, _ = await planner.plan_trip(req2, emit, prev_results=load_results(extras["results"]), parent="abc123",
                                       day_overrides=[DayOverride(day=2, title="Waterfalls", items=["Kempty Falls"])])
    assert tools - first == Counter({"groups": 1})
    assert plan2.parent == "abc123" and plan2.request.budget_inr == 30000
    assert plan2.days[1].title == "Waterfalls"
    assert any("(reused)" in m for _, _, m in events)
    # adding a stop runs that stop's steps and the legs touching it, nothing else for Mussoorie
    req3 = refine.apply_patch(plan.request, RefinePatch(summary="add", request_changes=TripRequestDraft(
        stops=[StopRequest(place="Mussoorie"), StopRequest(place="Rishikesh")])))
    assert req3.days == 6
    before = Counter(tools)
    await planner.plan_trip(req3, recorder()[1], prev_results=load_results(extras["results"]))
    ran = tools - before
    assert ran["acts"] == 1 and ran["stays"] == 1 and ran["leg"] == 2  # Mussoorie→Rishikesh, Rishikesh→Delhi


def test_apply_patch_removes_stop_and_keeps_rest():
    req = TripRequest(origin="Pune", stops=[StopRequest(place="Goa", nights=2), StopRequest(place="Gokarna", nights=2)], days=5)
    new = refine.apply_patch(req, RefinePatch(summary="drop", remove_stops=["gokarna"]))
    assert [s.place for s in new.stops] == ["Goa"] and new.origin == "Pune"


def test_results_roundtrip():
    data = {"season|x|10|": SeasonVerdict(place="x", month=10, score=8, label="Good"), "unknown|y": 1, "acts|x": None}
    back = load_results(dump_results(data))
    assert list(back) == ["season|x|10|"] and back["season|x|10|"].score == 8


async def test_intake_merges_draft_and_asks_server_side_questions(monkeypatch):
    async def fake_json(role, messages, model, **kw):
        assert "Hinglish" in messages[0]["content"] and "Current draft" in messages[0]["content"]
        return IntakeResult(request=TripRequestDraft(travelers=4, budget_inr=30000, interests=["Nature", "pahad"],
                                                     start_date=dt.date(2020, 1, 1)),
                            questions=[IntakeQuestion(field="stops", text="Kaunsa pahad?")], reply="4 log, 30k — samjha!")

    async def states(name):
        return ["Uttar Pradesh", "Bagmati"] if name == "Lalitpur" else []
    monkeypatch.setattr(llm, "complete_json", fake_json)
    monkeypatch.setattr(intake, "candidate_states", states)
    res = await intake.intake([ChatMessage(role="user", content="4 log, 30k mein pahad")],
                              TripRequestDraft(origin="Lalitpur", days=5), today=dt.date(2026, 12, 8))
    r = res.request
    assert (r.origin, r.days, r.travelers, r.interests) == ("Lalitpur", 5, 4, ["nature"])
    assert r.start_date is None  # past dates are dropped
    fields = [q.field for q in res.questions]
    assert set(fields[:2]) == {"start_date", "place"} and fields[2] == "stops" and not res.ready  # what planning needs comes first


async def test_chat_tool_loop_and_proposal(tools, no_llm, monkeypatch):
    plan, _ = await planner.plan_trip(REQ, recorder()[1])
    turns = iter([
        [{"id": "1", "type": "function", "function": {"name": "plan_section", "arguments": '{"name": "day 2"}'}}],
        [{"id": "2", "type": "function", "function": {"name": "propose_change", "arguments": '{"instruction": "cheaper"}'}}],
        [],
    ])
    seen_tools = []

    async def fake_stream(role, messages, tools=None, **kw):
        seen_tools.append(bool(tools))
        calls = next(turns)
        if not calls:
            yield {"type": "token", "text": "Done — press Apply."}
        yield {"type": "message", "message": {"role": "assistant", "content": "" if calls else "Done — press Apply.",
                                              **({"tool_calls": calls} if calls else {})}, "tool_calls": calls}

    async def fake_patch(p, instruction, said=None):
        assert said == "make it cheaper"
        return RefinePatch(summary="Budget ₹30,000", request_changes=TripRequestDraft(budget_inr=30000))
    monkeypatch.setattr(llm, "stream", fake_stream)
    monkeypatch.setattr(chat, "make_patch", fake_patch)
    events = [e async for e in chat.chat_turn(plan, [], "make it cheaper")]
    kinds = [e["type"] for e in events]
    assert kinds == ["tool", "tool", "proposal", "token", "done"]
    assert events[-1]["proposal"]["request_changes"]["budget_inr"] == 30000
    assert seen_tools == [True, True, False]  # after a proposal the model must just answer


def test_digest_fits_and_sections(tools):
    from backend.app.models import DayPlan, StopPlan, TripPlan
    st = StopPlan(name="Mussoorie, Uttarakhand", lat=0, lon=0, nights=3, activities=[Activity(name=f"P{i}", category="nature") for i in range(80)])
    plan = TripPlan(request=REQ, destination="Mussoorie", stops=[st],
                    days=[DayPlan(day=i, title=f"D{i}", items=["x" * 200] * 5) for i in range(1, 30)])
    assert len(digest.plan_digest(plan, max_chars=3000)) <= 3000
    assert digest.section(plan, "Day 3").startswith("Day 3")
    full = digest.section(plan, "mussoorie")
    assert "P20" in full and "None km" not in full


def test_refine_endpoint_creates_child_version(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app import main
    from backend.app.models import TripPlan
    from backend.app.store import PlanStore

    monkeypatch.setattr(main, "store", PlanStore(tmp_path / "app.db"))
    seen = {}

    async def fake_plan_trip(req, emit, **kw):
        seen.update(kw)
        return TripPlan(request=req, destination="Mussoorie", parent=kw.get("parent")), {"results": '{"stays|m": []}'}
    monkeypatch.setattr(planner, "plan_trip", fake_plan_trip)
    with TestClient(main.app) as c:
        slug = c.post("/api/plans", json={"origin": "Delhi", "destination": "Mussoorie", "days": 3, "travelers": 2}).json()["slug"]
        for _ in range(100):
            if c.get(f"/api/plans/{slug}").json()["status"] == "done":
                break
        assert "results" not in (c.get(f"/api/plans/{slug}").json()["extras"] or {})  # kept out of what the UI loads
        patch = {"summary": "cheaper", "request_changes": {"budget_inr": 20000}, "remove_stops": [], "day_overrides": []}
        r = c.post(f"/api/plans/{slug}/refine", json={"patch": patch}).json()
        for _ in range(100):
            child = c.get(f"/api/plans/{r['slug']}").json()
            if child["status"] == "done":
                break
        assert child["parent"] == slug and child["request"]["budget_inr"] == 20000
        assert seen["parent"] == slug and "stays|m" in seen["prev_results"]
        assert c.get(f"/api/plans/{slug}/chat").json() == []


def test_router_shares_load_and_fails_over_at_once():
    from backend.app.config import Settings

    both = llm.build_router(Settings(_env_file=None, groq_api_key="g", gemini_api_key="m"))
    model = {m["model_name"]: m["litellm_params"]["model"] for m in both.model_list}
    assert model["reasoner"].startswith("groq/") and model["fast"].startswith("gemini/")
    assert {"fast": ["reasoner"]} in both.fallbacks and {"reasoner": ["reasoner-fallback"]} in both.fallbacks
    assert both.num_retries == 0  # never wait out one provider's rate limit while the other is free
    for only in ({"groq_api_key": "g", "gemini_api_key": None}, {"groq_api_key": None, "gemini_api_key": "m"}):
        one = llm.build_router(Settings(_env_file=None, **only))
        assert {"reasoner", "fast", "chat", "extractor"} <= {m["model_name"] for m in one.model_list}
        assert one.num_retries == 2


async def test_one_short_second_try_when_both_providers_are_busy(monkeypatch):
    import litellm

    calls = []

    class Busy:
        async def acompletion(self, **k):
            calls.append(1)
            if len(calls) == 1:
                raise litellm.ServiceUnavailableError("high demand", "gemini", "flash")
            return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": "ok"})})]})

    monkeypatch.setattr(llm, "router", lambda: Busy())
    monkeypatch.setattr(llm, "BUSY_WAIT_S", 0)
    assert await llm.complete("fast", []) == "ok" and len(calls) == 2


@pytest.mark.parametrize("text,lang", [
    ("Make it one day shorter", "english"), ("Drop Tirthan Valley and take a cab home", "english"),
    ("Is any day too tiring for my parents?", "english"), ("What should I do in Leh for a day?", "english"),
    ("Kya khana try karein?", "hinglish"), ("Delhi se 4 log, 5 din, 40k mein Himachal", "hinglish"),
    ("sasta karo", "hinglish"), ("ek din kam kardo", "hinglish"), ("इसे सस्ता करो", "hindi"),
    ("இதை மலிவாக மாற்று", "other"), ("ok", None), ("", None),
])
def test_detects_the_users_language(text, lang):
    from backend.app import prompts

    assert prompts.detect_language(text) == lang


def test_reply_language_follows_the_latest_message_that_tells():
    from backend.app import prompts

    assert "ONLY in English" in prompts.reply_language("Make it cheaper please", "Kitna kharcha hoga?")
    assert "Hinglish (Hindi in Latin" in prompts.reply_language("ok", "Kitna kharcha hoga?")
    assert "ONLY in English" in prompts.reply_language(None)
    for p in (prompts.CHAT, prompts.REFINE, prompts.INTAKE):
        assert "{language_rule}" in p and "kitna" not in p
