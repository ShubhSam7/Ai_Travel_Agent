"""Reading the traveller's words into a TripBrief: ranges stay ranges, regions aren't towns, nothing is invented."""

import datetime as dt

from backend.app import llm
from backend.app.graph.agents import intake
from backend.app.graph.agents.brain import _region, fallback_brief
from backend.app.models import ChatMessage, IntakeQuestion, IntakeResult, TripBrief, TripRequest, TripRequestDraft
from backend.app.regions import Region
from tests.test_region_limit import ASKED


async def read(monkeypatch, words, **res):
    async def fake(*a, **k):
        return IntakeResult(**res)

    async def none(name):
        return []
    monkeypatch.setattr(llm, "complete_json", fake)
    monkeypatch.setattr(intake, "candidate_states", none)
    return await intake.intake([ChatMessage(role="user", content=words)], today=dt.date(2026, 12, 20))


async def test_the_sentence_that_failed(monkeypatch):
    r = await read(monkeypatch, ASKED, request=TripRequestDraft(stops=[{"place": "North East"}], travelers=4, start_date=dt.date(2027, 1, 1)),
                   brief=TripBrief(days_min=8, days_max=10, said={"days": "8-10 din"}),
                   questions=[IntakeQuestion(field=f, text="?") for f in ("budget_inr", "interests", "pace")])
    assert r.brief.region.name == "North East" and len(r.brief.region.states) == 8  # the model forgot it; the words didn't
    assert (r.brief.days_min, r.brief.days_max, r.request.days, r.brief.people, r.brief.open) == (8, 10, 10, 4, True)
    assert r.request.stops == []  # a region is never a town
    assert r.questions[0].field == "origin" and len(r.questions) == 3  # what's needed comes before what's nice to know


async def test_limits_nobody_said_are_dropped(monkeypatch):
    r = await read(monkeypatch, "Jibhi and Shoja, 5 days", request=TripRequestDraft(stops=[{"place": "Jibhi"}, {"place": "Shoja"}], days=5),
                   brief=TripBrief(region=Region(name="Himachal Pradesh", states=["Himachal Pradesh"]), avoid=["crowds"], must_haves=["snow"],
                                   said={"avoid": "hates busy tourist places", "must_haves": "wants to see snowfall"}))
    b = r.brief
    assert b.avoid == [] and b.must_haves == [] and b.region is None
    assert b.named_places == ["Jibhi", "Shoja"] and not b.open and (b.days_min, b.days_max) == (5, 5)


def test_a_checked_brief_is_final():
    req = TripRequest(origin="Lalitpur", description=ASKED)
    assert _region(req, None).name == "North East"
    free = req.model_copy(update={"brief": TripBrief(avoid=["crowds"], must_haves=["waterfalls"])})
    assert _region(free, Region(name="Kerala", states=["Kerala"])) is None  # they removed the region from the list
    b = fallback_brief(free)
    assert b.dealbreakers == ["crowds"] and b.must_haves == ["waterfalls"]
    assert TripBrief(days_min=10, days_max=8).days_min == 8
