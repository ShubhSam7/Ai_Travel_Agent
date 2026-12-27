"""Trips that don't fit the budget or the dates still help, and nothing closed, unrelated or empty reaches the chat."""

import datetime as dt

import pytest

from backend.app import ideas, llm, planner, safety
from backend.app.graph.agents import chat
from backend.app.graph.agents.intake import month_in, month_only
from backend.app.graph.agents.refine import apply_patch
from backend.app.models import Mode, PlanReview, RefinePatch, StopPlan, TravelLeg, TripBrief, TripPlan, TripRequest, WebFind
from backend.app.regions import Region
from mcp_servers.common.geocode import Place
from mcp_servers.research import logic as research
from tests.test_agents import MORE, models, opt, run  # noqa: F401
from tests.test_llm_layer import PLACES, tools  # noqa: F401

DELHI = Place("Delhi", 28.65, 77.23, "Delhi", "IN")
KAZA = Place("Kaza", 32.226, 78.072, "Himachal Pradesh", "IN")


async def trip(monkeypatch, there, back, **req):
    """A Delhi → Mussoorie trip with these routes, planned by the whole graph."""
    async def options(o, op, d, dp, n, reverse=False, on=None, month=None):
        return [x.model_copy(deep=True) for x in (there if op.name == "Delhi" else back)]
    monkeypatch.setattr(planner, "transport_options", options)
    state, _, _ = await run(TripRequest(**{"origin": "Delhi", "destination": "Mussoorie", "start_date": dt.date(2027, 1, 8),
                                           "days": 6, "travelers": 1, **req}))
    return state["plan"]


async def test_an_over_budget_trip_says_what_would_bring_it_down(tools, models, monkeypatch):  # noqa: F811
    bus = [opt("Cheapest", Mode.bus, 600, 900)]
    plan = await trip(monkeypatch, bus, bus)
    limit = plan.total_inr - 1500
    plan = await trip(monkeypatch, bus, bus, budget_inr=limit)
    assert plan.over_budget_inr and plan.review.status != "blocked"
    kinds = [i.kind for i in plan.ideas]
    assert "shorter" in kinds
    short = next(i for i in plan.ideas if i.kind == "shorter")
    assert "within your budget" in short.text
    days = int(short.ask.split()[2])
    again = await trip(monkeypatch, bus, bus, budget_inr=limit, days=days)
    assert again.over_budget_inr == 0 and again.ideas == []  # the idea keeps its promise


async def test_a_dearer_route_the_traveller_asked_for_is_named_as_the_saving(tools, models, monkeypatch):  # noqa: F811
    way = [opt("Cheapest", Mode.bus, 600, 900), opt("Fastest", Mode.flight, 120, 9000)]
    plan = await trip(monkeypatch, way, way, budget_inr=14000, route_prefs=[{"leg": "outbound", "mode": "flight"}])
    first = plan.ideas[0]
    assert first.kind == "cheaper" and first.text.startswith("Take the bus to Mussoorie: about ₹8,100 less") and first.ask == "Take the bus there"


async def test_a_trip_too_short_for_its_journeys_says_how_many_days_it_needs(tools, models, monkeypatch):  # noqa: F811
    slow = [opt("Cheapest", Mode.bus, 40 * 60, 900)]
    plan = await trip(monkeypatch, slow, slow, days=3)
    assert plan.review.status == "blocked"
    longer = next(i for i in plan.ideas if i.kind == "longer")
    need = int(longer.ask.split()[2])
    assert f"needs at least {need} days" in plan.review.summary
    said = ideas.outcome(plan)
    assert said.startswith(plan.review.summary) and longer.text in said and "within" not in said.split("What you could do")[0]
    assert (await trip(monkeypatch, slow, slow, days=need)).review.status != "blocked"


def blocked(month: int, *stops: Place, closed: str | None = None) -> TripPlan:
    legs = [TravelLeg(from_name="Delhi", to_name=stops[0].label, closed_pass=closed)]
    return TripPlan(request=TripRequest(origin="Delhi", destination="Kaza", start_date=dt.date(2027, month, 8), days=4),
                    destination="Kaza", legs=legs, stops=[StopPlan(name=p.label, lat=p.lat, lon=p.lon, nights=1) for p in stops],
                    review=PlanReview(status="blocked", summary="Not ready to use: there is no open road on these dates"))


def test_a_shut_road_says_when_it_opens_and_what_is_closer():
    found = ideas.for_trip(blocked(1, KAZA, closed="Kunzum Pass"), [1], set(), DELHI, [KAZA], 1)
    assert [i.kind for i in found] == ["later", "closer"]
    assert found[0].ask == "Move the trip to June"
    assert "Rishikesh" in found[1].text and not any(n in found[1].text for n in ("Auli", "Leh", "Spiti", "Goa"))


def test_a_trip_that_fits_gets_no_ideas():
    plan = blocked(1, KAZA)
    plan.review = PlanReview(status="approved")
    assert ideas.for_trip(plan, [1], set(), DELHI, [KAZA], 1) == []


# ---------------------------------------------------------------- closed in winter

def test_winter_links_leave_out_treks_in_the_mountains():
    ok = lambda i, t, m, s="Himachal Pradesh": safety.link_in_season(i, t, s, m)  # noqa: E731
    assert not ok("trekking", "Best treks near Kaza", 1)
    assert not ok("culture", "Parang La trek from Kaza", 1)
    assert ok("culture", "Key Monastery visiting hours", 1) and ok("trekking", "Best treks near Kaza", 9)
    assert ok("trekking", "Treks near Lonavala", 1, "Maharashtra")


async def test_a_january_plan_has_no_trek_links(tools, models, monkeypatch):  # noqa: F811
    async def web(place, interests, per_interest=4):
        return [WebFind(interest="trekking", title="Nag Tibba trek", url="https://a.example"),
                WebFind(interest="culture", title="Old churches", url="https://b.example")]
    monkeypatch.setattr(research, "activity_web", web)
    plan = await trip(monkeypatch, [opt("Cheapest", Mode.bus, 600, 900)], [opt("Cheapest", Mode.bus, 600, 900)])
    assert [w.title for w in plan.stops[0].web_finds] == ["Old churches"]


# ---------------------------------------------------------------- the chat

def kaza_plan(month: int = 1) -> TripPlan:
    return TripPlan(request=TripRequest(origin="Delhi", destination="Kaza", start_date=dt.date(2027, month, 8), days=6, travelers=1),
                    destination="Kaza", stops=[StopPlan(name="Kaza, Himachal Pradesh", lat=KAZA.lat, lon=KAZA.lon, nights=3, left_out=["Dhankar Lake"])])


def replies(monkeypatch, text: str, calls: list | None = None):
    """The model answers `text`, after the tool calls."""
    rounds = [calls or [], []] if calls else [[]]

    async def stream(role, messages, **kw):
        now = rounds.pop(0)
        yield {"type": "done", "message": {"role": "assistant", "content": "" if now else text}, "tool_calls": now}
    monkeypatch.setattr(llm, "stream", stream)


async def ask(plan, text):
    return [e async for e in chat.chat_turn(plan, [], text)][-1]


@pytest.mark.parametrize("said", ["", "The new trip is well within your budget."])
async def test_a_change_is_never_answered_with_silence(monkeypatch, said):
    async def patch(plan, instruction, said=""):
        return RefinePatch(summary="Make it 6 days.", request_changes={"days": 6})
    monkeypatch.setattr(chat, "make_patch", patch)
    replies(monkeypatch, said, [{"id": "1", "function": {"name": "propose_change", "arguments": '{"instruction": "6 days"}'}}])
    done = await ask(kaza_plan(), "Make it 6 days and keep it under 20000")
    assert done["content"] == "Make it 6 days. Planning the new version now." and done["proposal"]


async def test_the_chat_does_not_offer_what_is_snowed_in(monkeypatch):
    replies(monkeypatch, "I found nothing about it. Chandratal is accessible in January. Kunzum Pass is closed until June. Try Dhankar Lake.")
    assert (await ask(kaza_plan(), "What is Balaari Top?"))["content"] == "I found nothing about it. Kunzum Pass is closed until June."
    replies(monkeypatch, "Chandratal is lovely.")
    assert (await ask(kaza_plan(8), "Where to?"))["content"] == "Chandratal is lovely."


ROWS = [{"title": "Balaari (singer), top songs", "href": "https://music.example/balaari", "body": "New song Balaari Top 10, album out now"},
        {"title": "Top Hat | Learning platform", "href": "https://tophat.com/kaza", "body": "Balaari Top Kaza"},
        {"title": "Balaari Top: how to get there", "href": "https://hills.example/balaari-top", "body": "Balaari Top near Kaza, Himachal Pradesh"}]


@pytest.mark.parametrize("args", [{"query": "Balaari Top", "place": "Balaari Top"}, {"query": "Balaari Top", "place": "Kaza"}, {"query": "Balaari Top"}])
async def test_a_search_keeps_only_pages_about_the_place(monkeypatch, args):
    asked = []

    async def search(q, n=8):
        asked.append(q)
        return ROWS
    monkeypatch.setattr(research, "web_search", search)
    out = await chat.run_tool(kaza_plan(), "web_search", args)
    assert "hills.example" in out and "music.example" not in out and "tophat" not in out


async def test_a_search_with_nothing_relevant_says_so(monkeypatch):
    async def search(q, n=8):
        return ROWS[:2]
    monkeypatch.setattr(research, "web_search", search)
    assert (await chat.run_tool(kaza_plan(), "web_search", {"query": "Balaari Top"})).startswith("No results. Say you found nothing")


def test_only_the_first_of_run_together_titles_is_kept():
    assert research.one_title("10 Best trails and hikes in Kaza | AllTrails10 Best long trails in Kaza | AllTrailsTHE 5 BEST Kaza…") \
        == "10 Best trails and hikes in Kaza | AllTrails"
    for fine in ("Spiti Valley: 5-Day Homestay Trek from Kaza | GetYourGuide", "Kaza Guide - MakeMyTrip India travel stories and tips here"):
        assert research.one_title(fine) == fine


# ---------------------------------------------------------------- what they said

@pytest.mark.parametrize("words, month", [
    ("4 days in Spiti from Delhi in January on ₹20,000", 1), ("goa jaana hai december mein", 12), ("a week in may", 5),
    ("mar mein chalte hain", 3), ("we may go to Goa", None), ("october, no wait, in Nov", 11), ("4 days in Goa", None)])
def test_the_month_is_read_from_their_words(words, month):
    assert month_in(words) == month


@pytest.mark.parametrize("words, start, month", [
    ("Spiti in January", None, 1), ("Spiti in January", dt.date(2027, 1, 1), 1),  # the model made up the 1st
    ("Spiti on 1 January", dt.date(2027, 1, 1), None), ("new year in Goa, January", dt.date(2027, 1, 1), None),
    ("5 Jan se 4 din", dt.date(2027, 1, 5), None)])
def test_a_day_nobody_named_is_not_a_date(words, start, month):
    assert month_only(words, start) == month


# ---------------------------------------------------------------- the days and nights they asked for

async def test_nights_asked_for_survive_a_night_on_the_road(tools, models, monkeypatch):  # noqa: F811
    bus = [opt("Cheapest", Mode.bus, 30 * 60, 900)]
    plan = await trip(monkeypatch, bus, bus, stops=[{"place": "Mussoorie", "nights": 2}])
    assert plan.stops[0].nights == 2 and len(plan.days) == 5  # a day there, two nights, a day and a bit back


def test_make_it_6_days_gives_the_new_days_to_the_stop():
    was = TripRequest(origin="Delhi", stops=[{"place": "Kaza", "nights": 3}], start_date=dt.date(2027, 1, 8), days=4)
    longer = apply_patch(was, RefinePatch(summary="", request_changes={"days": 6}))
    assert longer.days == 6 and longer.stops[0].nights is None
    said = apply_patch(was, RefinePatch(summary="", request_changes={"stops": [{"place": "Kaza", "nights": 3}, {"place": "Tabo", "nights": 1}], "days": 6}))
    assert [s.nights for s in said.stops] == [None, 1]  # a night they just asked for is kept


async def test_the_place_they_are_going_to_is_never_a_shut_sight(tools, models, monkeypatch):  # noqa: F811
    from backend.app.models import Activity
    bus = [opt("Cheapest", Mode.bus, 600, 900)]
    plan = await trip(monkeypatch, bus, bus)
    st = plan.stops[0].model_copy(deep=True, update={"name": "Spiti (Kaza), Himachal Pradesh"})
    st.activities = [Activity(name=n, category="nature", season_ok=False) for n in ("Spiti", "Chandratal")]
    out = planner.compose(plan.request, [st], plan.legs)
    assert out.stops[0].left_out == ["Chandratal"]
    st = st.model_copy(deep=True, update={"name": "Kaza, Himachal Pradesh", "activities": [Activity(name="Spiti", category="nature", season_ok=False)]})
    asked = plan.request.model_copy(update={"brief": TripBrief(region=Region(name="Spiti", states=["Himachal Pradesh"]))})
    assert planner.compose(asked, [st], plan.legs).stops[0].left_out == []
