"""Delhi to Spiti in January: the repeat test for dates and times."""

import datetime as dt

from backend.app import money, planner, timeline
from backend.app.graph.agents import critic
from backend.app.graph.agents.narrator import state_budget
from backend.app.models import Activity, AiNotes, CostBand, Leg, Mode, PlanReview, RouteOption, StopPlan, TravelLeg, TripRequest

FREE = CostBand(low_inr=0, high_inr=0)
START = dt.date(2027, 1, 1)


def leg(mode, minutes, depart=None):
    return Leg(mode=mode, from_place="A", to_place="B", duration_min=minutes, depart=depart, cost=FREE)


def option(*legs):
    return RouteOption(label="Cheapest", legs=list(legs))


def spiti(nights, out, back):
    req = TripRequest(origin="Delhi", destination="Kaza", start_date=START, days=nights + 1, travelers=2)
    stop = StopPlan(name="Kaza, Himachal Pradesh", lat=32.226, lon=78.072, nights=nights,
                    activities=[Activity(name="Kaza market", category="culture", lat=32.22, lon=78.07, distance_km=0.5)])
    legs = [TravelLeg(from_name="Delhi", to_name="Kaza", options=[out]),
            TravelLeg(from_name="Kaza", to_name="Delhi", options=[back])]
    return planner.compose(req, [stop], legs)


def out_journey():  # overnight train in at 05:40, then 18 hours by bus
    return option(leg(Mode.train, 9 * 60, "20:40"), leg(Mode.bus, 18 * 60))


def test_waiting_and_travel_time_add_up_to_the_real_arrival():  # with time to change from the train to the bus
    assert timeline.span(out_journey().legs) == (20 * 60 + 40, timeline.DAY + 23 * 60 + 40 + timeline.CHANGE)


def test_late_train_waits_for_the_morning_before_the_road():
    times = timeline.schedule([leg(Mode.train, 120, "20:00"), leg(Mode.cab, 180)])
    assert times[1] == (timeline.DAY + timeline.MORNING, timeline.DAY + timeline.MORNING + 180)
    assert option(leg(Mode.train, 120, "20:00"), leg(Mode.cab, 180)).duration_min == 13 * 60


def test_change_of_trains_waits_for_the_next_departure():
    wait = leg(Mode.walk, 300)
    opt = option(leg(Mode.train, 600, "18:00"), wait, leg(Mode.train, 120, "09:00"))
    assert opt.duration_min == 17 * 60


def test_nothing_is_scheduled_before_arrival_and_the_trip_ends_at_home():
    p = spiti(2, out_journey(), option(leg(Mode.bus, 18 * 60), leg(Mode.train, 9 * 60, "20:00")))
    titles = [d.title for d in p.days]
    assert titles[:3] == ["Travel to Kaza", "On the way to Kaza", "Kaza market"]
    assert p.days[2].items[0] == "Arrive in Kaza about 00:25"  # half past midnight is the next day, not that evening
    assert titles[-1] == "Arrive home" and p.days[-1].date > START + dt.timedelta(days=2)
    assert p.stops[0].arrive == dt.date(2027, 1, 3) and p.stops[0].nights == 1
    assert any("after your planned last day" in w for w in p.warnings)


def test_more_days_give_real_time_at_the_destination():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    assert any("Kaza market" in i for d in p.days[2:4] for i in d.items)
    assert not any("Little time" in w for w in p.warnings)
    assert [d.title for d in p.days][-1] == "Head home" and len(p.days) == 5


def test_one_rounded_total_and_a_computed_budget_verdict():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    assert p.total_inr % 10 == 0 and p.over_budget_inr is None
    p.request.budget_inr = p.total_inr - 500
    assert p.over_budget_inr == 500
    assert money.budget_line(p).endswith(f"is ₹500 over your ₹{p.total_inr - 500:,} budget.")


def test_the_model_cannot_claim_the_trip_is_within_budget():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    p.request.budget_inr = 1000
    notes = state_budget(AiNotes(overview="A calm trip. It fits your budget nicely.", watch_outs=["Within budget!", "Carry cash."]), p)
    assert notes.overview.startswith("A calm trip. Budget check:") and "fits your budget" not in notes.overview
    assert " over your ₹1,000 budget." in notes.overview and notes.watch_outs == ["Carry cash."]


def test_the_critic_blocks_impossible_closed_and_false_lines():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    p.request.budget_inr = 1000
    p.stops[0].left_out = ["Pin Parvati trek"]
    p.days[0].items.append("Kaza market")  # still on the way
    p.days[2].items += ["Day hike: Pin Parvati trek", "All of this is within your budget", "Kaza market"]
    p.ai = AiNotes(overview="Try the Pin Parvati trek. Carry cash.")
    found = critic.guard(p)
    assert sorted(i["kind"] for i in found) == ["budget", "closed", "time"]
    lines = [i for d in p.days for i in d.items]
    assert "Kaza market" not in p.days[0].items and "Kaza market" in p.days[2].items
    assert not any("Pin Parvati" in i or "within your budget" in i for i in lines)
    assert p.ai.overview == "Carry cash."


def test_a_journey_that_leaves_before_it_lands_blocks_the_plan():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    assert critic.guard(p) == []
    p.legs[1].depart_day = 0
    review = PlanReview()
    critic.block(review, critic.guard(p))
    assert review.status == "blocked" and not review.issues[0].fixed
