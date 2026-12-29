"""The trips people score, and how far the AI judge agrees with them.

  scored/<set>/trips.json        the picked trips, copied so a later run can't change what was scored
  scored/<set>/scores-<who>.json what a person said
  scored/<set>/judge.json        what the judge said, per version of the judge

All of it stays on this machine (git-ignored): it holds map and web data that may not be republished, and people's own words.
Half the trips are for tuning the judge, half for one honest check. A case is in one half only, and held-back cases only in the check half.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import checks, shown, trace
from .cases import ROOT

SCORED = ROOT / "scored"
SECOND = 10          # how many trips a second person scores
WITHIN, TRUST = 1, 0.8


def faults(case: dict[str, Any], t: dict[str, Any]) -> int:
    """How weak the code checks find a trip. Only for picking a mix; nobody who scores sees it."""
    return sum(3 if c.hard else 1 for c in checks.run(case, t) if not c.ok)


def finished(cases: list[dict[str, Any]], run: Path) -> list[dict[str, Any]]:
    """Every run in the folder that ended in a trip a person can score."""
    out = []
    for c in cases:
        for f in [run / f"{c['id']}.json", *sorted(run.glob(f"{c['id']}.*.json"))]:
            if f.exists() and not trace.cut_short(t := json.loads(f.read_text())) and shown.scorable(c, t):
                out.append({"case": c, "trip": t, "run": run.name, "file": f.stem, "faults": faults(c, t)})
    return out


def _mix(s: Any) -> str:
    return hashlib.sha256(str(s).encode()).hexdigest()


def pick(found: list[dict[str, Any]], total: int = 40) -> list[dict[str, Any]]:
    """`total` trips over as many cases as possible, weakest and best of each case first, split in two halves by case."""
    if len(found) < total:
        raise ValueError(f"only {len(found)} finished trips so far, {total} needed: run more repeats first")
    by: dict[str, list[dict]] = {}
    for x in sorted(found, key=lambda x: (-x["faults"], x["file"])):
        by.setdefault(x["case"]["id"], []).append(x)
    for k, xs in by.items():
        by[k] = [xs[0], *reversed(xs[1:])]  # the weakest, then from the best
    held = {k: bool(xs[0]["case"].get("held_back")) for k, xs in by.items()}
    order = sorted(by, key=lambda k: (not held[k], _mix(k)))
    chosen: dict[str, list[dict]] = {k: [] for k in by}
    while (left := total - sum(map(len, chosen.values()))) > 0:
        for k in [k for k in order if len(chosen[k]) < len(by[k])][:left]:
            chosen[k].append(by[k][len(chosen[k])])
    halves: dict[str, list[dict]] = {"tune": [], "check": [x for k in order if held[k] for x in chosen[k]]}
    weak = lambda h: sum(x["faults"] > 0 for x in halves[h])  # noqa: E731
    for k in sorted((k for k in order if not held[k]), key=lambda k: (-len(chosen[k]), -sum(x["faults"] for x in chosen[k]), _mix(k))):
        room = [h for h in halves if len(halves[h]) + len(chosen[k]) <= (total + 1) // 2] or [min(halves, key=lambda h: len(halves[h]))]
        halves[min(room, key=lambda h: (weak(h), len(halves[h])))] += chosen[k]
    rows = sorted(((h, x) for h, xs in halves.items() for x in xs), key=lambda r: _mix(r[1]["file"]))
    return [{"no": i, "half": h, **x} for i, (h, x) in enumerate(rows, 1)]


def second(trips: list[dict[str, Any]]) -> list[int]:
    """The trips for a second person: from both halves in turn, each a different case."""
    out, seen = [], set()
    halves = [[x for x in trips if x["half"] == h] for h in ("tune", "check")]
    for x in [x for i in range(len(trips)) for xs in halves for x in xs[i:i + 1]]:
        if x["case"]["id"] not in seen and len(out) < SECOND:
            seen.add(x["case"]["id"])
            out.append(x["no"])
    return sorted(out)


# ---------------------------------------------------------------- files

def trips(name: str) -> list[dict[str, Any]]:
    f = SCORED / name / "trips.json"
    if not f.exists():
        raise SystemExit(f"no set of trips called {name}: make one with `python -m evals pick RUN --set {name}`")
    return json.loads(f.read_text())


def make(name: str, found: list[dict[str, Any]], total: int = 40) -> list[dict[str, Any]]:
    f = SCORED / name / "trips.json"
    if f.exists():
        raise SystemExit(f"the set {name} exists and may already be scored: choose another name with --set")
    try:
        rows = pick(found, total)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    f.parent.mkdir(parents=True, exist_ok=True)
    trace.save(f, rows)
    return rows


def _whole(row: dict[str, Any]) -> bool:
    return all(isinstance(row.get("scores", {}).get(q), int) and str(row.get("why", {}).get(q) or "").strip() for q in shown.QUESTIONS)


def said(name: str, who: str) -> dict[str, dict[str, Any]]:
    f = SCORED / name / f"scores-{who}.json"
    return json.loads(f.read_text()) if f.exists() else {}


def keep(name: str, who: str, no: int, scores: dict[str, Any], why: dict[str, Any]) -> bool:
    """Save one trip's scores, finished or not. True when all four scores and reasons are there."""
    if any(q not in shown.QUESTIONS or type(v) is not int or v not in shown.SCALE for q, v in scores.items()) or any(q not in shown.QUESTIONS or not isinstance(v, str) for q, v in why.items()):
        raise ValueError("a score is a whole number from 1 to 5, for one of the four questions")
    row = {"scores": scores, "why": {q: v.strip()[:500] for q, v in why.items()}, "at": dt.datetime.now().isoformat(timespec="seconds")}
    trace.save(SCORED / name / f"scores-{who}.json", said(name, who) | {str(no): row})
    return _whole(row)


def done(name: str, who: str) -> dict[str, dict[str, int]]:
    return {no: r["scores"] for no, r in said(name, who).items() if _whole(r)}


def blind(run: str) -> str | None:
    """The set made from this run that the owner is still scoring. Until it's done, nobody should show the judge's scores for the run."""
    for f in sorted(SCORED.glob("*/trips.json")):
        rows = json.loads(f.read_text())
        if any(x["run"] == run for x in rows) and len(done(f.parent.name, "owner")) < len(rows):
            return f.parent.name
    return None


def people(name: str) -> list[str]:
    return sorted((f.stem.removeprefix("scores-") for f in (SCORED / name).glob("scores-*.json")), key=lambda w: (w != "owner", w))


# ---------------------------------------------------------------- agreement

def agreement(human: dict[str, dict[str, int]], judge: dict[str, dict[str, int]]) -> dict[str, Any] | None:
    """How close two sets of scores are, on the trips both have. A trip is weak when the human gave a 1 or 2 on some question,
    and it's caught when the judge gave a 1 or 2 on one of those same questions."""
    both = sorted(set(human) & set(judge), key=int)
    pairs = [(human[n][q], judge[n][q]) for n in both for q in shown.QUESTIONS]
    if not pairs:
        return None
    share = lambda ok: round(sum(ok) / len(pairs), 3)  # noqa: E731
    low = {n: [q for q in shown.QUESTIONS if human[n][q] <= 2] for n in both}
    weak = [n for n in both if low[n]]
    caught = [n for n in weak if any(judge[n][q] <= 2 for q in low[n])]
    alarms = [n for n in both if not low[n] and any(judge[n][q] <= 2 for q in shown.QUESTIONS)]
    within = share([abs(a - b) <= WITHIN for a, b in pairs])
    return {"trips": len(both), "scores": len(pairs), "within_1": within, "exact": share([a == b for a, b in pairs]),
            "same_answer": max(share([abs(a - k) <= WITHIN for a, _ in pairs]) for k in shown.SCALE),  # what no judgement at all would reach
            "leans": round(sum(b - a for a, b in pairs) / len(pairs), 2), "weak": len(weak), "caught": len(caught), "false_alarms": len(alarms),
            "human_scores": dict(sorted(Counter(a for a, _ in pairs).items())),
            "trusted": within >= TRUST and len(caught) * 2 > len(weak)}


def judged(name: str, version: str) -> dict[str, dict[str, int]]:
    f = SCORED / name / "judge.json"
    rows = json.loads(f.read_text()).get(version, {}).get("trips", {}) if f.exists() else {}
    return {no: {q: r["scores"][q]["score"] for q in shown.QUESTIONS} for no, r in rows.items()}


def trust(version: str) -> dict[str, Any]:
    """Where the judge stands, from every set on this machine: tested only on a check half that is wholly scored."""
    out: dict[str, Any] = {"state": "untested", "sets": []}
    for d in sorted(SCORED.glob("*/trips.json")):
        name, rows = d.parent.name, json.loads(d.read_text())
        half = {h: {str(x["no"]) for x in rows if x["half"] == h} for h in ("tune", "check")}
        human, judge, who = done(name, "owner"), judged(name, version), people(name)
        only = lambda s, h: {k: v for k, v in s.items() if k in half[h]}  # noqa: E731, B023
        row: dict[str, Any] = {"set": name, "trips": len(rows), "scored": len(set(human) & (half["tune"] | half["check"])), "tune": agreement(only(human, "tune"), only(judge, "tune")), "check": None,
               "people": {w: agreement(human, done(name, w)) for w in who if w != "owner"}, "checked_before": 0}
        if half["check"] <= set(human) and half["check"] <= set(judge):
            row["check"] = agreement(only(human, "check"), only(judge, "check"))
            versions = json.loads((d.parent / "judge.json").read_text())
            mine = versions[version].get("checked", "")
            row["checked_before"] = sum(bool(v.get("checked")) and v["checked"] < mine for k, v in versions.items() if k != version)
            out["state"] = "trusted" if row["check"]["trusted"] else "not trusted"
        out["sets"].append(row)
    return out


def words(tr: dict[str, Any]) -> list[str]:
    """The judge's standing in plain sentences, for the report and the terminal."""
    pct = lambda x: f"{x:.0%}"  # noqa: E731
    out = {"untested": ["The judge has not been tested against a person's scores yet, so read its numbers as a guess."],
           "trusted": ["The judge agrees with your scores well enough to be trusted as a warning."],
           "not trusted": ["The judge does not agree with your scores well enough yet."]}[tr["state"]]
    for s in tr["sets"]:
        out.append(f"Set {s['set']}: you scored {s['scored']} of {s['trips']} trips.")
        for h, name in (("tune", "Tuning trips"), ("check", "Check trips")):
            if a := s[h]:
                weak = f"it caught {a['caught']} of the {a['weak']} trips you scored 1 or 2 on something" if a["weak"] else "you scored none of them 1 or 2, so nobody knows if it would catch a weak trip"
                out.append(f"{name} ({a['trips']}): within 1 point of you on {pct(a['within_1'])} of scores, the same on {pct(a['exact'])}; {weak}, with {a['false_alarms']} false alarms. "
                           f"Giving every trip the same score would be within 1 point on {pct(a['same_answer'])}.")
        if s["checked_before"]:
            out.append(f"These check trips had already tested {s['checked_before']} earlier version(s) of the judge, so the number flatters it. Pick and score new trips for a clean one.")
        for w, a in s["people"].items():
            if a:
                out.append(f"{w} scored {a['trips']} of the same trips and is within 1 point of you on {pct(a['within_1'])}.")
    return out
