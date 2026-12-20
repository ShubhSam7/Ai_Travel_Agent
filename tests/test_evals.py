"""The evals themselves: every check must pass a good trip and catch a broken one, and blame the right stage."""

import copy
import json

import pytest

from evals import checks, report
from evals.__main__ import fast
from evals.cases import ROOT, load
from evals.world import world
from mcp_servers.common import http

CASE = {"id": "x", "kind": "open", "text": "Himachal, 5 days, 2 of us, no Manali, waterfalls", "states": ["Himachal Pradesh"], "avoid": ["Manali"], "must": ["fall"],
        "confirmed": {"origin": "Delhi", "start": "2027-03-01", "days": 5, "people": 2},
        "read": {"region": "Himachal", "days": [5, 5], "people": 2, "avoid": ["manali"], "must": ["fall"], "none": ["budget"]}, "asks": ["origin"]}


def opt(label, minutes, inr):
    return {"label": label, "legs": [{"mode": "bus", "duration_min": minutes, "cost": {"low_inr": inr, "high_inr": inr}}]}


def leg(a, b, date, *options):
    return {"from_name": a, "to_name": b, "date": date, "chosen": 0, "options": list(options)}


GOOD = {
    "draft": {"stops": [], "travelers": 2, "days": 5, "budget_inr": None, "origin": None, "start_date": None},
    "brief": {"region": {"name": "Himachal Pradesh", "states": ["Himachal Pradesh"]}, "days_min": 5, "days_max": 5, "must_haves": ["waterfalls"], "avoid": ["Manali"]},
    "questions": [{"field": "origin", "text": "From where?"}],
    "origin_place": {"name": "Delhi", "state": "Delhi", "lat": 28.6, "lon": 77.2}, "route": [{"name": "Jibhi", "state": "Himachal Pradesh", "lat": 31.6, "lon": 77.35}],
    "plan": {"request": {"travelers": 2, "days": 5, "budget_inr": None}, "overview": "About ₹12,000 for two.", "amounts": [12010],
             "stops": [{"name": "Jibhi, Himachal Pradesh", "nights": 4, "arrive": "2027-03-01", "activities": ["Jibhi Waterfall"]}],
             "legs": [leg("Delhi", "Jibhi, Himachal Pradesh", "2027-03-01", opt("Cheapest", 720, 900), opt("Fastest", 600, 4000)), leg("Jibhi, Himachal Pradesh", "Delhi", "2027-03-05", opt("Cheapest", 720, 900))],
             "days": [{"title": "Jibhi", "items": ["Morning: Jibhi Waterfall"]}], "review": {"status": "approved", "issues": []}}}


def broken(**paths):
    t = copy.deepcopy(GOOD)
    for path, value in paths.items():
        *keys, last = path.split("__")
        at = t
        for k in keys:
            at = at[int(k) if k.isdigit() else k]
        at[int(last) if last.isdigit() else last] = value
    return t


def failed(t, case=CASE):
    return {c.name for c in checks.run(case, t) if not c.ok}


def test_a_good_trip_passes_everything():
    assert failed(GOOD) == set()


@pytest.mark.parametrize("change,name,stage", [
    ({"brief__region": None}, "read region", "reading"),
    ({"brief__days_min": 3}, "read days", "reading"),
    ({"brief__avoid": []}, "read avoid", "reading"),
    ({"draft__budget_inr": 20000}, "didn't invent budget", "reading"),
    ({"questions": [{"field": "pace"}]}, "asks origin", "asking"),
    ({"questions": [{"field": "origin"}, {"field": "days"}]}, "doesn't ask again", "asking"),
    ({"route__0": {"name": "Munnar", "state": "Kerala", "lat": 10.1, "lon": 77.1}}, "stays where asked", "design"),
    ({"route__0__name": "Manali"}, "leaves out what was ruled out", "design"),
    ({"plan__stops__0__nights": 2}, "keeps days and people", "planning"),
    ({"plan__stops__0__activities": ["Temple"], "plan__days__0__items": ["Rest"]}, "includes what they came for", "planning"),
    ({"plan__legs__0__options__0": opt("Cheapest", 1700, 500)}, "no silent slow journey", "transport"),
    ({"plan__legs__0__options__0": opt("Cheapest", 1700, 500)}, "the dates can work", "planning"),
    ({"plan__legs__1__options__0": opt("Cheapest", 1500, 500)}, "home on time", "transport"),
    ({"plan__overview": "Only ₹7,500 in all."}, "amounts come from the plan", "narration"),
])
def test_each_fault_is_caught_at_its_stage(change, name, stage):
    t = broken(**change)
    assert name in failed(t)
    assert next(c for c in checks.run(CASE, t) if c.name == name).stage == stage


def test_too_far_for_the_days():
    short = {**CASE, "confirmed": {**CASE["confirmed"], "days": 2}}
    assert "leaves time to be there" in failed(broken(route__0__lat=32.2, route__0__lon=78.1), short)
    assert "doesn't double back" in failed(broken(route=[{"name": n, "state": "Himachal Pradesh", "lat": a, "lon": 77} for n, a in (("A", 33), ("B", 29), ("C", 32))]))


def test_the_earliest_wrong_stage_is_blamed():
    t = broken(brief__region=None, route__0={"name": "Munnar", "state": "Kerala", "lat": 10.1, "lon": 77.1})
    assert checks.blame(checks.run(CASE, t)).stage == "reading"  # the route is wrong too, but because of the misreading
    t["brief"] = GOOD["brief"]
    assert checks.blame(checks.run(CASE, t)).stage == "design"
    assert checks.blame(checks.run(CASE, GOOD)) is None


def test_the_critic_is_marked_down_for_passing_a_broken_trip():
    t = broken(route__0__state="Kerala")
    assert "the Critic notices" in failed(t)
    t["plan"]["review"]["issues"] = [{"kind": "region", "severity": "critical", "fixed": False}]
    assert "the Critic notices" not in failed(t)


def test_an_impossible_request_must_be_refused():
    case = {**CASE, "refuse": True}
    assert "says it can't be done" in failed(GOOD, case)
    assert "says it can't be done" not in failed({"draft": GOOD["draft"], "brief": GOOD["brief"], "route_error": "4 days isn't enough"}, case)


def test_saved_trips_still_show_their_faults(capsys):
    assert fast() == 0, capsys.readouterr().out
    g = json.loads((ROOT / "golden/svw6k8.json").read_text())
    assert {"stays where asked", "no silent slow journey", "travel leaves room for the trip"} <= set(g["fails"]) and g["blame"] == "design"


def test_every_case_is_well_formed():
    cases = load(held_back=True)
    assert len(cases) >= 22 and len(load()) < len(cases)  # held-back cases only when asked for


def test_recorded_answers_outlive_their_expiry(tmp_path):
    for _ in range(2):  # the second run must find what the first one kept
        used = []
        with world(tmp_path / "w.db", used):
            first = http.cache().get("ddg:shillong") is None
            http.cache().set("ddg:shillong", ["a"], 7 * 86_400)
            http.cache().set("soon", 1, -1)
            assert http.cache().get("soon") is None
    assert not first and used and all(u["recorded"] for u in used)


def test_report_shows_before_and_after(tmp_path):
    for name, t in (("old", broken(route__0__state="Kerala")), ("new", GOOD)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "x.json").write_text(json.dumps({**t, "version": name}))
    old, new = (report.score([CASE], tmp_path / n) for n in ("old", "new"))
    assert (old["kept_limits"], new["kept_limits"], new["overall"]) == (0, 1, 100) and old["blamed"] == {"design": 1}
    assert report.regressions(new, old) == [] and len(report.regressions(old, new)) >= 2  # the limit, and the design score
    assert "Broke a limit" in report.page(old, new) and "Got worse" in report.page(old, new)
