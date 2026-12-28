"""AI-written lines follow the season: no hike, shut pass or unlisted village in a mountain winter, and the bus they
name is the bus in the plan. The lines marked "live" were written for a January trip to Spiti (8dcksq, uagekr)."""

import datetime as dt

import pytest

from backend.app import planner, season_text
from backend.app.digest import plan_digest
from backend.app.graph.agents import chat, critic
from backend.app.models import Activity, AiNotes, DayNote, Leg, Mode, Tip
from backend.app.rides import name_bus_right
from mcp_servers.common.geocode import Place
from mcp_servers.geo import logic as geo
from tests.test_budget_text import talk
from tests.test_closed_roads import DELHI, KAZA, MANALI, roads  # noqa: F401
from tests.test_timeline import leg, option, out_journey, spiti

HIKE = ("Another free day for optional short hikes nearby (e.g., Langza) if you feel acclimatized, otherwise continue "
        "soaking up the serene atmosphere and warm up with a hot tea.")  # live
JAN = [season_text.spot("Spiti (Kaza), Himachal Pradesh", 1)]
PLAN = "Delhi Kalka Spiti (Kaza) The old monk kaza Kaza market"


def unsafe(text, spots=JAN, open_=()):
    return season_text.unsafe(text, spots, open_, PLAN)


@pytest.mark.parametrize("text", [
    HIKE, "Take a short hike in the snow above town.", "Enjoy an easy trek, but avoid going alone.",
    "Hike up the ridge if the road isn't closed.", "Visit Langza for its fossils.", "Take a cab up to Hikkim and Komic.",
    "See nearby villages such as Kaza, Langza and Hikkim.", "Head to Key Monastery after breakfast.",
    "Subah Langza jao aur photo lo.", "Thoda trekking karo.", "पास में ट्रेक करें।", "January is great for trekking."])
def test_unsafe_ideas_in_a_mountain_winter(text):
    assert unsafe(text)


@pytest.mark.parametrize("text", [
    "Hiking trails around Kaza are closed in January.", "Avoid hikes and treks: paths are under snow.", "Skip any trekking today.",
    "Rohtang and Kunzum passes are closed, so trekking options are limited.", "Don't plan to visit Langza.",
    "Trips to Langza are not possible now.", "Wear hiking boots for the icy lanes.", "Trekking band hai.", "In June you can hike to Langza.",
    "Take a gentle walk to Kaza market.", "Explore Kaza’s narrow lanes and visit the local monastery.", "Head to Sol Cafe for thukpa.",
    "Explore Himalayan food in town.", "Expect a price hike at New Year.", "Head to Delhi by bus."])
def test_warnings_and_safe_advice_stay(text):
    assert not unsafe(text)


def test_the_place_and_month_decide():
    at = season_text.spot
    assert not unsafe(HIKE, [at("Kaza, Himachal Pradesh", 6)]) and not unsafe("Hike to Langza.", [at("Coorg, Karnataka", 1)])
    assert unsafe("Try rafting.", [at("Rishikesh, Uttarakhand", 7)]) and not unsafe("Try rafting.", [at("Rishikesh, Uttarakhand", 10)])
    both = [at("Udaipur, Rajasthan", 1), *JAN]
    assert not unsafe("Hike up to the fort in Udaipur.", both) and unsafe("Hike around Kaza.", both) and unsafe("Go for a hike.", both)


def test_an_activity_known_to_be_open_can_be_named():
    dec = [season_text.spot("Sankri, Uttarakhand", 12)]
    assert not unsafe("Morning: Kedarkantha trek", dec, ["Kedarkantha trek"])
    assert unsafe("Morning: Kedarkantha trek, then a hike to the ridge", dec, ["Kedarkantha trek"])


def january(**notes):
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    p.ai = AiNotes(**notes)
    return p


def test_the_live_note_and_every_other_ai_line_lose_the_hike():
    p = january(overview="A cold, quiet trip to Kaza. Go hiking around Langza. January is icy.",
                day_notes=[DayNote(day=4, note=HIKE), DayNote(day=5, note="Rest well. Drive up to Hikkim. Drink water.")],
                top_tips=[Tip(text="Trek to Langza."), Tip(text="Walk around the town.")],
                watch_outs=["Cross Kunzum Pass early.", "Kunzum Pass is closed.", "Hiking trails are closed by snow."])
    p.days[-1].items = ["Morning: hike to Langza", "Explore the market"]
    issues = critic.guard(p)
    assert p.ai.overview == "A cold, quiet trip to Kaza. January is icy."
    assert [(n.day, n.note) for n in p.ai.day_notes] == [(5, "Rest well. Drink water.")]
    assert [t.text for t in p.ai.top_tips] == ["Walk around the town."]
    assert p.ai.watch_outs == ["Kunzum Pass is closed.", "Hiking trails are closed by snow."]
    assert p.days[-1].items == ["Explore the market"] and any(i["kind"] == "closed" for i in issues)


def test_the_plan_keeps_open_sights_and_the_model_is_told_the_rule():
    p = january(overview="Visit Tabo Monastery. Visit Langza.")
    p.stops[0].activities.append(Activity(name="Tabo Monastery", category="culture", lat=32.09, lon=78.38))
    critic.guard(p)
    assert p.ai.overview == "Visit Tabo Monastery."
    assert "hiking, trekking and camping are usually closed or unsafe around Kaza in January" in plan_digest(p)
    p.request.start_date = dt.date(2027, 6, 10)
    for s in p.stops:
        s.arrive = dt.date(2027, 6, 11)
    assert "Season check" not in plan_digest(p)


async def test_the_chat_says_why_instead_of_suggesting_a_hike(monkeypatch):
    talk(monkeypatch, "Yes, Langza is lovely. You can take a short hike to Langza. Dress warmly.")
    events = [e async for e in chat.chat_turn(january(), [], "Can we walk around Langza?")]
    assert "hike" not in "".join(e["text"] for e in events if e["type"] == "token")
    said = events[-1]["content"]
    assert "short hike" not in said and "Dress warmly." in said and "Season check: hiking, trekking and camping are usually closed" in said


async def test_the_chat_can_suggest_an_open_place_it_looked_up(monkeypatch):
    async def found(plan, name, args):
        return "Tabo Monastery (culture, 40 km)"
    monkeypatch.setattr(chat, "run_tool", found)
    call = {"id": "1", "function": {"name": "nearby_places", "arguments": '{"place": "Kaza", "interest": "culture"}'}}
    rounds = [[call], []]

    async def stream(role, messages, **kw):
        yield {"type": "message", "message": {"role": "assistant", "content": "Visit Tabo Monastery."}, "tool_calls": rounds.pop(0)}
    monkeypatch.setattr(chat.llm, "stream", stream)
    events = [e async for e in chat.chat_turn(january(), [], "What else is there near Kaza?")]
    assert events[-1]["content"] == "Visit Tabo Monastery."


def bus(kind):
    return Leg(mode=Mode.bus, from_place="A", to_place="B", duration_min=60, operator=kind, cost={"low_inr": 1, "high_inr": 1})


@pytest.mark.parametrize("said,right", [
    ("Catch the AC sleeper bus for your return journey.", "Catch the bus for your return journey."),  # live
    ("Board an AC Volvo coach.", "Board a coach."), ("Take an air-conditioned overnight bus.", "Take an air-conditioned overnight bus."),
    ("Sleeper buses leave at 6.", "Buses leave at 6."), ("Take a comfortable sleeper bus.", "Take a comfortable bus."),
    ("Book sleeper class on the train, then the bus.", "Book sleeper class on the train, then the bus.")])
def test_a_plain_bus_is_not_called_a_sleeper(said, right):
    assert name_bus_right(said, [bus("ordinary")]) == right
    assert name_bus_right(said, [bus("ac_sleeper")]) == said and name_bus_right(said, []) == said


def test_each_day_names_its_own_bus():
    p = spiti(4, option(bus("ordinary")), option(bus("ac_sleeper")))
    p.ai = AiNotes(day_notes=[DayNote(day=1, note="Take the AC sleeper bus."), DayNote(day=5, note="Take the AC sleeper bus.")])
    p.legs[0].options[0].note = "A comfy AC sleeper bus"
    critic.guard(p)
    assert [n.note for n in p.ai.day_notes] == ["Take the bus.", "Take the AC sleeper bus."]
    assert p.legs[0].options[0].note == "A comfy bus"


async def test_no_sleeper_coach_is_offered_on_the_road_to_spiti_or_ladakh(roads):  # noqa: F811
    for a, b in ((KAZA, DELHI), (DELHI, KAZA)):
        rides = [x for o in await planner.transport_options(a.name, a, b.name, b, 2, on=dt.date(2027, 1, 5)) for x in o.legs if x.mode is Mode.bus]
        assert rides and all(x.operator == "ordinary" and "sleeper" not in x.notes for x in rides)
    kinds = lambda r: [x["operator"] for x in r["bus_options"]]  # noqa: E731
    assert kinds(await geo.road_route(Place("Leh", 34.1526, 77.5771, "Ladakh", "IN"), DELHI, month=7)) == ["ordinary"]
    assert kinds(await geo.road_route(MANALI, DELHI, month=7)) == ["ordinary", "ac_sleeper"]
