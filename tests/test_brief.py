"""Reading the traveller's words into a TripBrief: ranges stay ranges, regions aren't towns, nothing is invented."""

import datetime as dt

import pytest
from pydantic import ValidationError

from backend.app import llm
from backend.app.graph.agents import intake
from backend.app.graph.agents.brain import _region, fallback_brief
from backend.app.models import ChatMessage, IntakeQuestion, IntakeResult, RefinePatch, TripBrief, TripRequest, TripRequestDraft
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


NULLS = """{"request": {"origin": null, "stops": [{"place": "Hampi", "nights": null}, {"place": null, "nights": 2}], "start_date": null, "days": null,
 "travelers": null, "interests": null, "pace": null}, "brief": {"region": null, "days_min": null, "who": null, "must_haves": null, "avoid": ["crowds", null],
 "said": {"region": null, "days": null, "avoid": "no crowds"}}, "questions": [{"field": "origin", "text": null}, {"field": "days", "text": "How long?", "options": null}], "reply": null}"""


async def test_null_and_missing_fields_mean_not_said(monkeypatch):
    calls = []

    async def answer(*a, **k):
        calls.append(1)
        return NULLS

    async def none(name):
        return []
    monkeypatch.setattr(llm, "complete", answer)
    monkeypatch.setattr(intake, "candidate_states", none)
    r = await intake.intake([ChatMessage(role="user", content="hampi, no crowds")], today=dt.date(2026, 12, 20))
    assert len(calls) == 1  # understood as it is: no second call to repair it
    assert [s.place for s in r.request.stops] == ["Hampi"] and r.request.travelers is None and r.request.interests == []
    assert (r.brief.who, r.brief.must_haves, r.brief.avoid, r.brief.said, r.reply) == ("", [], ["crowds"], {"avoid": "no crowds"}, "")
    assert "days" in [q.field for q in r.questions] and all(q.text for q in r.questions)


def test_an_answer_that_is_really_wrong_is_still_refused():
    for text in ('{"request": {"days": "soon"}}', '{"request": {"stops": [{}], "days": 900}}', '[]'):
        with pytest.raises(ValidationError):
            llm.read_json(text, IntakeResult)
    with pytest.raises(ValidationError):
        llm.read_json('{"summary": null}', RefinePatch)  # a change nobody can name is no change


async def test_a_wish_to_leave_something_out_is_kept_as_one(monkeypatch):
    r = await read(monkeypatch, "Coorg, waterfalls but nothing tiring, without night buses",
                   brief=TripBrief(must_haves=["waterfalls", "nothing tiring", "without night buses"], avoid=["no night buses"],
                                   said={"must_haves": "waterfalls but nothing tiring, without night buses"}))
    assert r.brief.must_haves == ["waterfalls"] and r.brief.avoid == ["night buses", "tiring"] and r.brief.said["avoid"]
    r = await read(monkeypatch, "Hampi, sunrise not to be missed", brief=TripBrief(must_haves=["not to be missed sunrise"], said={}))
    assert r.brief.must_haves == ["not to be missed sunrise"] and r.brief.avoid == []


@pytest.mark.parametrize("words,n", [("honeymoon in Coorg", 2), ("me and my husband, Goa", 2), ("solo trip to Hampi", 1), ("main akela jaunga", 1),
                                     ("me and my wife with our 4 year old", None), ("honeymoon with friends", None), ("a couple of days in Goa", None),
                                     ("not alone", None), ("family ke saath", None)])
def test_words_that_settle_how_many(words, n):
    assert intake.party(words) == n


async def test_nobody_is_asked_what_they_already_said(monkeypatch):
    """"4 days is too short, make it 12?" kept the trip from being planned, on the AI's own guess. The plan works that out."""
    r = await read(monkeypatch, "Delhi to Munnar and Shimla from 5 March, 4 days",
                   request=TripRequestDraft(origin="Delhi", stops=[{"place": "Munnar"}, {"place": "Shimla"}], days=4, start_date=dt.date(2027, 3, 5)),
                   questions=[IntakeQuestion(field="days", text="4 days is too short. Make it 12?"), IntakeQuestion(field="travelers", text="How many of you?")])
    assert [q.field for q in r.questions] == ["travelers"] and r.ready
