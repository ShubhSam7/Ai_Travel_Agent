"""Repeat runs, the scoring page and the AI judge. No AI, no network: the judge's answers here are written by hand."""

import asyncio
import http.client
import json
import threading

import pytest

from evals import desk, judge, report, run, scored, shown, trace
from evals.cases import load
from tests.test_evals import CASE, GOOD, broken

BAD = broken(route__0__state="Kerala")
OUT = {**GOOD, "ai": [{"role": "fast", "ok": False, "error": "RateLimitError"}]}


def put(folder, case, *traces):
    folder.mkdir(parents=True, exist_ok=True)
    for n, t in enumerate(traces, 1):
        if t:
            trace.save(trace.file(folder, case, n), {"case": case, "version": "v1", "app": "a", **t})
    return folder


# ---------------------------------------------------------------- repeats

@pytest.mark.parametrize("traces,verdict,passed,done", [
    ((GOOD, GOOD, GOOD), "pass", 3, 3), ((GOOD, BAD, GOOD), "unsteady", 2, 3), ((BAD, BAD, GOOD), "unsteady", 1, 3), ((BAD, BAD, BAD), "fail", 0, 3),
    ((GOOD, GOOD), "unfinished", 2, 2), ((BAD, GOOD), "unsteady", 1, 2),
    ((GOOD, GOOD, OUT), "unfinished", 2, 2),  # a run that lost its AI to a free limit is neither a pass nor a fail
])
def test_each_case_gets_a_pass_rate(tmp_path, traces, verdict, passed, done):
    r = report.score([CASE], put(tmp_path / "r", "x", *traces), repeat=3)
    row = r["rows"][0]
    assert (row["verdict"], row["passed"], row["runs"], row["ok"]) == (verdict, passed, done, verdict == "pass")
    assert r["verdicts"][verdict] == ["x"] and r["kept_limits"] == (verdict == "pass")
    assert f"{passed}/{done}" in report.page(r, None) and report.SAID[verdict] in report.page(r, None)


def test_a_case_that_never_ran_is_named(tmp_path):
    r = report.score([CASE, {**CASE, "id": "y"}], put(tmp_path / "r", "x", GOOD), repeat=3)
    assert r["missing"] == ["y"] and "Not run" in report.page(r, None)


def test_becoming_unsteady_counts_as_worse(tmp_path):
    then, now = (report.score([CASE], put(tmp_path / k, "x", GOOD, t, GOOD)) for k, t in (("a", GOOD), ("b", BAD)))
    assert any(w.startswith("x: used to keep its limits") for w in report.regressions(now, then)) and report.regressions(then, now) == []


@pytest.fixture
def rounds(tmp_path, monkeypatch):
    """`run` with a stand-in for the app: it hands out the traces in `script` and notes which case was asked for."""
    asked, script = [], []

    async def one(case, full):
        asked.append(case["id"])
        run_t = dict(script.pop(0) if script else GOOD)
        now_ai.extend(run_t.pop("ai", [{"role": "fast", "ok": True}]))
        return {"case": case["id"], "route_s": 1, **run_t}

    now_ai: list = []

    class Calls:
        def __init__(self, into):
            nonlocal now_ai
            now_ai = into

        __enter__ = __exit__ = lambda self, *a: None

    monkeypatch.setattr(run, "one", one)
    monkeypatch.setattr(run.trace, "ai_calls", Calls)
    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr(run, "PAUSE_S", 0)
    monkeypatch.setattr(run, "LIMIT_WAITS_S", (0, 0, 0))
    monkeypatch.setattr(run, "version", lambda app: "v1")
    monkeypatch.setattr(run, "fingerprint", lambda app: "a")
    cases = [CASE, {**CASE, "id": "y"}]
    go = lambda **kw: asyncio.run(run.run(cases, "r", tmp_path, True, kw.pop("fresh", False), tmp_path / "w.db", **{"repeat": 3, **kw}))  # noqa: E731
    return go, asked, script, tmp_path / "r"


def test_repeats_are_kept_apart_and_go_round_by_round(rounds):
    go, asked, _, out = rounds
    go()
    assert asked == ["x", "y"] * 3 and sorted(f.name for f in out.glob("*.json")) == ["x.2.json", "x.3.json", "x.json", "y.2.json", "y.3.json", "y.json"]


def test_a_stopped_round_carries_on(rounds, capsys):
    go, asked, _, _ = rounds
    go(max_calls=2)
    assert asked == ["x", "y"] and "4 runs to go" in capsys.readouterr().out
    go(max_calls=2)
    assert asked == ["x", "y"]  # the cap is for the day, not for one command: the live site needs the rest
    go()
    assert asked == ["x", "y"] * 3  # nothing twice
    go()
    assert len(asked) == 6


def test_a_used_up_limit_stops_the_round_and_saves_nothing(rounds, capsys):
    go, asked, script, out = rounds
    script += [GOOD, OUT, OUT, OUT, OUT]
    go()
    assert asked == ["x", "y", "y", "y", "y"] and [f.name for f in out.glob("*.json")] == ["x.json"] and "used up or too busy" in capsys.readouterr().out


def test_a_short_wait_is_enough_for_a_per_minute_limit(rounds):
    go, asked, script, out = rounds
    script += [OUT]
    go(repeat=1)
    assert asked == ["x", "x", "y"] and not trace.cut_short(json.loads((out / "x.json").read_text()))


def test_the_report_says_when_another_model_wrote_some_of_the_runs(tmp_path):
    by = lambda m: {**GOOD, "ai": [{"role": "reasoner", "prompt": "p", "ok": True, "model": m}]}  # noqa: E731
    put(tmp_path / "r", "x", by("a"), by("b"))
    put(tmp_path / "s", "x", by("a"), by("a"))
    assert "another AI model" in report.page(report.score([CASE], tmp_path / "r"), None)
    assert "another AI model" not in report.page(report.score([CASE], tmp_path / "s"), None)


def test_a_failed_run_is_kept_not_tried_again(rounds):
    go, asked, script, _ = rounds
    script += [{"read_error": "bad JSON", "route_error": "no route"}, {**GOOD, "plan": None, "plan_error": "crashed"}]
    go(repeat=1)
    go(repeat=1)
    assert asked == ["x", "y"]


def test_two_versions_never_share_a_pass_rate(rounds, monkeypatch):
    go, asked, _, _ = rounds
    go(repeat=1)
    monkeypatch.setattr(run, "fingerprint", lambda app: "b")
    with pytest.raises(SystemExit, match="another version"):
        go()
    go(repeat=1, fresh=True)
    assert len(asked) == 4


# ---------------------------------------------------------------- picking and scoring

def found(n_cases=16, each=3):
    held = [{**CASE, "id": f"h{i}", "held_back": True} for i in range(3)]
    cases = [*held, *({**CASE, "id": f"c{i}"} for i in range(n_cases))]
    return [{"case": c, "trip": {**(GOOD if n else BAD), "case": c["id"]}, "run": "r", "file": f"{c['id']}.{n + 1}", "faults": 0 if n else 4} for c in cases for n in range(each)]


def test_the_pick_is_mixed_and_split_by_case():
    rows = scored.pick(found(), 40)
    halves = {h: [x for x in rows if x["half"] == h] for h in ("tune", "check")}
    cases = {h: {x["case"]["id"] for x in xs} for h, xs in halves.items()}
    assert [x["no"] for x in rows] == list(range(1, 41)) and {h: len(xs) for h, xs in halves.items()} == {"tune": 20, "check": 20}
    assert not cases["tune"] & cases["check"] and {"h0", "h1", "h2"} <= cases["check"]  # held-back trips never tune the judge
    assert len(cases["tune"] | cases["check"]) == 19 and all(any(x["faults"] for x in xs) and any(not x["faults"] for x in xs) for xs in halves.values())
    assert rows == scored.pick(found(), 40)


def test_too_few_trips_is_said_not_hidden():
    with pytest.raises(ValueError, match="only 9 finished trips"):
        scored.pick(found(0), 40)


def test_refusals_and_cut_short_runs_are_not_for_scoring(tmp_path):
    put(tmp_path / "r", "x", GOOD, OUT, {**GOOD, "plan": None})
    assert [x["file"] for x in scored.finished([CASE], tmp_path / "r")] == ["x"] and scored.finished([{**CASE, "refuse": True}], tmp_path / "r") == []


@pytest.fixture
def desk_set(tmp_path, monkeypatch):
    monkeypatch.setattr(scored, "SCORED", tmp_path / "scored")
    scored.make("s", found(), 40)
    return "s"


FULL = {"scores": dict.fromkeys(shown.QUESTIONS, 3), "why": dict.fromkeys(shown.QUESTIONS, "fine")}


def test_a_set_is_never_overwritten(desk_set):
    with pytest.raises(SystemExit, match="already be scored"):
        scored.make(desk_set, found(), 40)


@pytest.fixture
def page(desk_set):
    servers = []

    def start(who="owner"):
        s = desk.server(desk_set, who, 0)
        servers.append(s)
        threading.Thread(target=s.serve_forever, daemon=True).start()

        def call(method, path, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", s.server_address[1], timeout=5)
            c.request(method, path, json.dumps(body) if body is not None else None, {**({"Content-Type": "application/json"} if body is not None else {}), **headers})
            r = c.getresponse()
            return r.status, r.read().decode()
        return call
    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def test_the_page_gives_nothing_away(page, desk_set):
    trace.save(scored.SCORED / desk_set / "judge.json", {judge.version(): {"model": "m", "trips": {"1": {"trip": "", "scores": {q: {"score": 1, "reason": "SECRET", "points_at": ["d1"]} for q in shown.QUESTIONS}}}}})
    code, body = page()("GET", "/trips")
    got = json.loads(body)
    assert code == 200 and len(got["trips"]) == 40 and set(got["trips"][0]) == {"no", "trip", "done", "mine"}
    assert not any(w in body for w in ("SECRET", "faults", "half", "held_back", "judge", '"case"', '"file"', '"ai"'))


def test_scores_are_saved_and_come_back(page, desk_set):
    call = page()
    code, body = call("POST", "/score", {"no": 3, "scores": {"fit": 4}, "why": {"fit": "went where asked"}})
    assert code == 200 and json.loads(body) == {"done": False} and scored.done(desk_set, "owner") == {}
    assert json.loads(call("POST", "/score", {"no": 3, **FULL})[1]) == {"done": True}
    trip = next(t for t in json.loads(call("GET", "/trips")[1])["trips"] if t["no"] == 3)
    assert trip["done"] and trip["mine"] == FULL and scored.done(desk_set, "owner") == {"3": FULL["scores"]}


@pytest.mark.parametrize("body", [{"no": 99, **FULL}, {"no": 3, **FULL, "scores": {"fit": 6}}, {"no": 3, **FULL, "scores": {"fit": "4"}}, {"no": 3, **FULL, "scores": {"fit": True}},
                                  {"no": 3, "scores": {"other": 3}, "why": {}}, {"no": 3}, [], {"no": 3, "scores": {}, "why": {"fit": "x" * 30_000}}])
def test_nonsense_is_refused(page, desk_set, body):
    assert page()("POST", "/score", body)[0] == 400 and scored.said(desk_set, "owner") == {}


def test_other_websites_cannot_reach_it(page, desk_set):
    call = page()
    assert call("GET", "/trips", Host="evil.example")[0] == 403
    assert call("POST", "/score", {"no": 3, **FULL}, Origin="https://evil.example")[0] == 403
    assert call("POST", "/score", {"no": 3, **FULL}, **{"Content-Type": "text/plain"})[0] == 403
    assert scored.said(desk_set, "owner") == {}


def test_a_second_person_gets_ten_and_never_sees_the_owners(page, desk_set):
    page()("POST", "/score", {"no": 3, **FULL})
    got = json.loads(page("asha")("GET", "/trips")[1])["trips"]
    assert len(got) == 10 and not any(t["mine"]["scores"] for t in got)
    with pytest.raises(SystemExit):
        desk.server(desk_set, "../x", 0)


# ---------------------------------------------------------------- the judge

def says(**scores):
    return {q: scores.get(q, 4) for q in shown.QUESTIONS}


def test_agreement_is_counted_right():
    human = {"1": says(), "2": says(pace=1), "3": says(fit=2, pace=5), "4": says()}
    it = {"1": says(), "2": says(pace=2), "3": says(fit=5, pace=5), "4": says(advice=2), "9": says()}
    a = scored.agreement(human, it)
    assert (a["trips"], a["scores"], a["within_1"], a["weak"], a["caught"], a["false_alarms"], a["trusted"]) == (4, 16, 0.875, 2, 1, 1, False)  # one of two is not most
    it["3"]["fit"] = 1
    assert scored.agreement(human, it)["trusted"]
    assert not scored.agreement({"1": says()}, {"1": says()})["trusted"]  # no weak trip: nobody knows if it would catch one
    assert scored.agreement({}, it) is None


GOOD_ANSWER = json.dumps({q: {"score": 3, "reason": "long rides", "points_at": ["t1", "zz9"]} for q in shown.QUESTIONS})


def test_an_answer_must_rest_on_the_plan():
    known = shown.ids(shown.view(CASE, GOOD))
    assert judge.read(f"```json\n{GOOD_ANSWER}\n```", known).fit.points_at == ["t1"]
    for bad in (GOOD_ANSWER.replace('"t1", ', ""), GOOD_ANSWER.replace("3", "6"), GOOD_ANSWER.replace("3", "3.5"), GOOD_ANSWER.replace('"fit"', '"fits"'), "no"):
        with pytest.raises(ValueError):
            judge.read(bad, known)


@pytest.fixture
def answers(monkeypatch):
    said, calls = [], []

    async def ask(messages):
        calls.append(messages)
        a = said.pop(0) if said else GOOD_ANSWER
        if isinstance(a, Exception):
            raise a
        return a, 0

    async def no_wait(s):
        pass
    monkeypatch.setattr(judge, "ask", ask)
    monkeypatch.setattr(judge.asyncio, "sleep", no_wait)
    return said, calls


def test_the_judge_carries_on_after_a_limit_and_never_marks_its_own_work(tmp_path, answers):
    said, calls = answers
    own = {**GOOD, "ai": [{"role": "fast", "ok": True, "model": "qwen/qwen3.8-27b"}]}
    rows = [("a", CASE, GOOD), ("own", CASE, own), ("b", CASE, GOOD)]
    said += ["nonsense", GOOD_ANSWER, judge.LimitReached()]
    assert set(asyncio.run(judge.fill(tmp_path / "judge.json", rows))) == {"a"}  # asked again once, then the limit
    assert set(asyncio.run(judge.fill(tmp_path / "judge.json", rows))) == {"a", "b"} and len(calls) == 4


def test_the_check_half_waits_for_the_owner_and_is_used_once(desk_set, answers, monkeypatch, capsys):
    _, calls = answers
    with pytest.raises(SystemExit, match="waits for the owner"):
        asyncio.run(judge.check(desk_set))
    assert not calls and scored.trust(judge.version())["state"] == "untested"
    for x in scored.trips(desk_set):
        scored.keep(desk_set, "owner", x["no"], {**FULL["scores"], "pace": 2 if x["faults"] else 3}, FULL["why"])
    asyncio.run(judge.tune(desk_set))
    assert len(calls) == 20 and scored.trust(judge.version())["state"] == "untested"  # tuning proves nothing
    asyncio.run(judge.check(desk_set))
    tr = scored.trust(judge.version())
    assert len(calls) == 40 and tr["state"] == "not trusted" and tr["sets"][0]["check"]["caught"] == 0  # all 3s: close on average, blind to weak trips
    assert "same score would be within 1 point on 100%" in " ".join(scored.words(tr))
    monkeypatch.setattr(judge, "MODEL", "groq/other")
    with pytest.raises(SystemExit, match="already tested"):
        asyncio.run(judge.check(desk_set))
    asyncio.run(judge.check(desk_set, again=True))
    assert scored.trust(judge.version())["sets"][0]["checked_before"] == 1


def test_quality_only_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(scored, "SCORED", tmp_path / "scored")
    runs = {}
    for name, mark in (("then", 4), ("now", 2)):
        put(tmp_path / name, "x", GOOD)
        trace.save(tmp_path / name / "judge.json", {judge.version(): {"model": "m", "trips": {"x": {"trip": "", "scores": {q: {"score": mark} for q in shown.QUESTIONS}}}}})
        runs[name] = report.score([CASE], tmp_path / name)
    now, then = runs["now"], runs["then"]
    assert (now["quality"], then["quality"]) == (2, 4) and report.quality_drops(now, then) == ["x: 4.0 → 2.0 of 5"]
    assert report.regressions(now, then) == [] and now["kept_limits"] == 1 and "warning, not a failure" in report.page(now, then) and "not been tested" in report.page(now, then)


def test_the_report_hides_the_judge_while_the_owner_is_scoring(tmp_path, desk_set):
    put(tmp_path / "r", "x", GOOD)
    trace.save(tmp_path / "r" / "judge.json", {judge.version(): {"model": "m", "trips": {"x": {"trip": "", "scores": {q: {"score": 2} for q in shown.QUESTIONS}}}}})
    r = report.score([CASE], tmp_path / "r")
    assert r["quality"] is None and r["judge_hidden"] == desk_set and "hidden until the owner" in report.page(r, None)
    for no in range(1, 41):
        scored.keep(desk_set, "owner", no, **FULL)
    assert report.score([CASE], tmp_path / "r")["quality"] == 2


def test_both_scorers_read_the_same_trip():
    v = shown.view(CASE, GOOD)
    assert {"t1", "t2", "d1", "s1"} <= shown.ids(v) and "₹" in shown.text(v) and CASE["text"] in shown.text(v)
    assert "{" not in judge.prompt().split("Answer with only this JSON:")[0] and not any(c["id"] in judge.prompt() for c in load(held_back=True))
