"""Is the whole trip practical? Chennai to Kaza in three days once came out as "arriving on the afternoon of June 15":
the final check works the plan out from the real journeys, looks for faster ones, and blocks what can't be done."""

import datetime as dt

import pytest

from backend.app import planner, timeline, timing
from backend.app.graph import graph as G
from backend.app.graph.agents import critic
from backend.app.models import AiNotes, CostBand, DayNote, DayOverride, Leg, Mode, RouteOption, StopPlan, TravelLeg, TripRequest
from mcp_servers.common.geocode import Place
from mcp_servers.research import logic as research
from tests.test_agents import models, run  # noqa: F401
from tests.test_llm_layer import tools  # noqa: F401

START = dt.date(2027, 6, 15)
CHENNAI, KAZA = Place("Chennai", 13.08, 80.27, "Tamil Nadu", "IN"), Place("Kaza", 32.22, 78.07, "Himachal Pradesh", "IN")
H = 60


def leg(mode, minutes, depart=None, pp=1000):
    return Leg(mode=mode, from_place="A", to_place="B", duration_min=minutes, depart=depart, cost=CostBand(low_inr=pp, high_inr=pp))


def option(label, *legs):
    return RouteOption(label=label, legs=list(legs))


def by_train(pp=1000):  # the live plan: 43h15 from 09:45, then 17h53 by bus
    return option("Cheapest", leg(Mode.train, 43 * H + 15, "09:45", pp), leg(Mode.bus, 17 * H + 53, pp=pp))


def by_air(pp=9000):
    return option("Fastest", leg(Mode.flight, 5 * H + 16, pp=pp), leg(Mode.bus, 15 * H + 50, pp=pp))


@pytest.fixture
def kaza(tools, models, monkeypatch):  # noqa: F811
    """Chennai to Kaza and back with stubbed routes; returns a planner of the trip."""
    async def geocode(name, *_):
        return CHENNAI if "chennai" in name.lower() else KAZA
    monkeypatch.setattr(G, "geocode", geocode)

    async def go(days, *routes, nights=None, **kw):
        async def options(*a, **k):
            return [r() for r in routes]
        monkeypatch.setattr(planner, "transport_options", options)
        req = TripRequest(origin="Chennai", stops=[{"place": "Kaza", "nights": nights or days - 1}], start_date=START, days=days,
                          travelers=2, **kw)
        state, events, _ = await run(req)
        return state["plan"], events, models[1]
    return go


def there_and_back(out, back, nights=2, days=3, start=START):
    req = TripRequest(origin="Chennai", stops=[{"place": "Kaza", "nights": nights}], start_date=start, days=days, travelers=2)
    legs = [TravelLeg(from_name="Chennai", to_name="Kaza", options=out), TravelLeg(from_name="Kaza", to_name="Chennai", options=back)]
    return planner.compose(req, [StopPlan(name="Kaza", lat=32.2, lon=78.1, nights=nights)], legs), {"nights": [nights]}


# --- the graph: search again, then block

async def test_three_days_to_kaza_is_blocked_and_never_described(kaza):
    plan, events, asked = await kaza(3, by_train, by_air)
    assert plan.review.status == "blocked"
    assert plan.review.summary == ("Not possible in 3 days: even the quickest way found reaches Kaza about 03:51 on Wed 16 Jun, "
                                   "and the whole trip needs at least 4 days")
    assert plan.warnings[0].startswith("Not possible in 3 days")
    assert [lg.pick.label for lg in plan.legs] == ["Fastest", "Fastest"]  # the faster way was tried first
    assert plan.ai is None and "AiNotes" not in asked                     # nothing to praise
    assert any(m.startswith("No summary") for _, _, m in events)


async def test_a_faster_route_that_fits_replaces_the_slow_one(kaza):
    plan, _, _ = await kaza(5, by_train, by_air)
    assert plan.review.status == "revised" and "Fastest" in [lg.pick.label for lg in plan.legs]
    assert next(i for i in plan.review.issues if i.kind == "dates").fixed
    assert len(plan.days) == 5 and plan.days[-1].title in ("Head home", "Arrive home")
    assert not any(i.severity == "critical" and not i.fixed for i in plan.review.issues)  # rest after the long ride too


async def test_the_slow_cheap_route_stays_when_there_is_time_for_it(kaza):
    plan, _, _ = await kaza(10, by_train, by_air)
    assert plan.legs[0].pick.label == "Cheapest" and not any(i.kind == "dates" for i in plan.review.issues)
    assert len(plan.days) == 10


async def test_saving_money_never_makes_the_trip_impossible(kaza):
    plan, _, _ = await kaza(4, by_train, by_air, budget_inr=5000)
    assert plan.review.status != "blocked" and [lg.pick.label for lg in plan.legs] == ["Fastest", "Fastest"]
    assert any("cheaper routes take too long for these dates" in i.message for i in plan.review.issues)


async def test_a_trip_with_no_set_length_is_not_blocked(kaza):
    plan, _, _ = await kaza(None, by_train, nights=2)
    assert plan.review.status != "blocked"


# --- the check itself

def test_the_route_the_traveller_asked_for_is_kept_and_named_as_the_cause():
    plan, state = there_and_back([by_train(), by_air()], [by_air()], nights=3, days=4)
    state |= {"adjustments": {"fit_dates": True}, "transit_report": {"legs": [{"key": "Chennai→Kaza", "forced": True}]}}
    [issue] = critic.dates(plan, state)
    assert issue["fix"] is None and issue["message"].endswith("with the route you asked for. Another route would fit")


def test_an_unknown_travel_time_is_said_not_assumed():
    plan, state = there_and_back([option("Cheapest", leg(Mode.bus, None))], [by_air()], days=6, nights=5)
    assert any(i["kind"] == "time" and "from Chennai to Kaza is unknown" in i["message"] for i in critic.review(plan, state))


def test_the_search_and_the_day_plan_agree_on_the_length():
    for days in range(3, 12):
        for out in ([by_train()], [by_air()]):
            plan, _ = there_and_back(out, [by_air()], nights=days - 1, days=days)
            [way] = planner.ways(plan.legs, [days - 1], 2, {0, 1})
            assert len(plan.days) == max(way.days, days), days


def test_changing_trains_takes_time_but_the_first_ride_and_a_walk_do_not():
    first, second = timeline.schedule([leg(Mode.train, 120, "08:00"), leg(Mode.bus, 60)])
    assert first == (8 * H, 10 * H) and second[0] == 10 * H + timeline.CHANGE
    missed = timeline.schedule([leg(Mode.train, 120, "08:00"), leg(Mode.train, 60, "10:20")])
    assert missed[1][0] == timeline.DAY + 10 * H + 20  # 20 minutes is no connection: the next one is tomorrow
    made = timeline.schedule([leg(Mode.train, 120, "08:00"), leg(Mode.train, 60, "10:50")])
    assert made[1][0] == 10 * H + 50


def test_an_overnight_ride_home_from_the_last_day_is_fine():
    night = option("Overnight", leg(Mode.bus, 9 * H, "21:00"))
    plan, state = there_and_back([option("Bus", leg(Mode.bus, 6 * H))], [night])
    assert critic.dates(plan, state) == []
    assert any("the morning after your last day" in w for w in plan.warnings)


# --- what the texts say

@pytest.fixture
def plan():
    p, _ = there_and_back([by_train()], [by_air()], nights=5, days=6)
    return p


@pytest.mark.parametrize("text", [
    "You take the train, arriving on the afternoon of June 15.", "Two relaxed days in Kaza follow.",
    "Reach Kaza on 16 June and rest.", "You arrive in Kaza on Day 1.", "Then a 30\u2011hour bus to Kaza.", "Travel days are long (120\u202fh total).", "You get home on 18 June."])
def test_a_wrong_time_is_found(plan, text):
    assert timing.says_wrong_time(plan, text)


def test_a_right_time_is_left_alone(plan):
    lg = plan.legs[0]
    day = START + dt.timedelta(days=lg.arrive_day)
    for text in (f"You reach Kaza about {lg.arrive_time} on {day.day} June.", f"Arrive in Kaza on Day {lg.arrive_day + 1}.",
                 "Reach the monastery by 9 am to beat the crowds.", "Leave Chennai on 15 June.", "The 43h train is long, then an 18-hour bus.",
                 "Flying saves 38 hours compared with the train.", "The hot springs are open 24 hours.", "Kaza is quiet and high up."):
        assert not timing.says_wrong_time(plan, text), text


def test_false_times_leave_the_summary_and_the_real_ones_go_in(plan):
    plan.ai = AiNotes(overview="Kaza is quiet and high up. You arrive on the afternoon of June 15.",
                      day_notes=[DayNote(day=1, note="Check in and explore the market."), DayNote(day=2, note="Keep snacks for the road.")])
    critic.guard(plan)
    assert plan.ai.overview.startswith("Kaza is quiet and high up. Travel times: you reach Kaza about ")
    assert [n.day for n in plan.ai.day_notes] == [2]


def test_nobody_checks_in_while_still_on_the_road(plan):
    from backend.app.graph.agents.composer import apply_day_overrides
    apply_day_overrides(plan, [DayOverride(day=2, items=["Check in: Hotel Spiti", "Carry water"])])
    found = critic.guard(plan)
    assert plan.days[1].items == ["Carry water"] and any("before you can be there" in i["message"] for i in found)


# --- web results

async def test_web_results_are_about_visiting_the_place_and_listed_once(monkeypatch):
    rows = [{"title": "T.O.P (rapper), a day in Kaza", "href": "https://www.britannica.com/top", "body": "BigBang singer"},
            {"title": "TOP definition", "href": "https://dictionary.cambridge.org/top", "body": "top places, kaza"},
            {"title": "Top Hat | Learning platform", "href": "https://tophat.com/", "body": "Visit Kaza University"},
            {"title": "Kaza Nedir", "href": "https://sozluk.example/kaza", "body": "Kaza ne demek"},
            {"title": "Top Hat", "href": "https://hats.example/", "body": "Hats"},
            {"title": "12 Places to visit in Kaza", "href": "https://guide.example/kaza", "body": "Monasteries"}]

    async def search(q, n=8):
        return rows
    monkeypatch.setattr(research, "web_search", search)
    finds = await research.activity_web("Kaza, Himachal Pradesh", ["nature", "sightseeing"])
    assert [f.url for f in finds] == ["https://guide.example/kaza"]
