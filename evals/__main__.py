"""Trip evals.

  python -m evals fast                         checks on saved trips: no AI, no keys, seconds
  python -m evals quick [case ...] [options]   real AI on recorded research
  python -m evals report RUN [--against RUN]   compare two runs
  python -m evals pick RUN [--set NAME]        copy 40 trips of a run into a set for a person to score
  python -m evals score [--set NAME]           open the scoring page on this computer (--who NAME for a second person, --port N)
  python -m evals judge RUN                    the AI judge scores a run's trips, for the report
  python -m evals judge --set NAME [--check]   compare the judge with the owner: the tuning half, or once the check half (--again to repeat)

Options for quick: --plan (the whole trip, not only reading and route), --held-back (before a deploy), --label NAME,
--repeat N (each case N times; stopping is safe, the same command carries on), --max-calls N (AI calls in 24 hours before it stops,
150 if not given: the live site shares the free daily limits), --app PATH (another version of the app), --fresh (repeat what's done), --against RUN.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import checks, desk, judge, report, scored, trace
from .cases import ROOT, load


def fast() -> int:
    """Saved trips whose faults are known: the checks must still find exactly those."""
    wrong = 0
    for f in sorted((ROOT / "golden").glob("*.json")):
        g = json.loads(f.read_text())
        found = checks.run(g["case"], g["trace"])
        failed, first = sorted(c.name for c in found if not c.ok), checks.blame(found)
        ok = failed == sorted(g["fails"]) and (first.stage if first else None) == g["blame"]
        wrong += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {f.stem}: {len(failed)} faults, blamed on {first.stage if first else 'nothing'}" + ("" if ok else f"\n     found {failed}\n     expected {sorted(g['fails'])}, {g['blame']}"))
    return 1 if wrong else 0


def _folder(label: str) -> Path:
    run = ROOT / "runs" / label
    if not run.is_dir():
        raise SystemExit(f"no run called {label} in {run.parent}")
    return run


def _said(now: dict, then: dict | None, page: Path) -> None:
    every = f", all {now['repeat']} times" if now["repeat"] > 1 else ""
    print(f"\n{now['kept_limits']}/{now['cases']} kept every hard limit{every}" + (f" (before: {then['kept_limits']}/{then['cases']})" if then else "") + f", {now['overall']}% of checks passed")
    if now["repeat"] > 1:
        rate = {r["case"]: f"{r['case']} {r['passed']}/{r['runs']}" for r in now["rows"]}
        for v, name in (("unsteady", "unsteady"), ("fail", "fail"), ("unfinished", "not finished")):
            if now["verdicts"][v]:
                print(f"{name}: {', '.join(rate[c] for c in now['verdicts'][v])}")
    if now["missing"]:
        print(f"not run: {', '.join(now['missing'])}")
    if now["judge_hidden"]:
        print(f"judge: hidden until the owner has scored the set {now['judge_hidden']}")
    elif now["quality"] is not None:
        print(f"judge (only a warning): {now['quality']} of 5" + (f" (before: {then['quality']})" if then and then["quality"] is not None else ""))
    print("".join(f"quality warning: {d}\n" for d in report.quality_drops(now, then)) + str(page))


def main() -> int:
    ap = argparse.ArgumentParser(prog="evals", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["fast", "quick", "report", "pick", "score", "judge"])
    ap.add_argument("names", nargs="*")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--held-back", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--repeat", type=int, default=1, metavar="N")
    ap.add_argument("--max-calls", type=int, default=150, metavar="N")
    ap.add_argument("--label", default="now")
    ap.add_argument("--against")
    ap.add_argument("--app", type=Path, default=ROOT.parent)
    ap.add_argument("--set", dest="set_", metavar="NAME")
    ap.add_argument("--trips", type=int, default=40, metavar="N")
    ap.add_argument("--who", default="owner", metavar="NAME")
    ap.add_argument("--port", type=int, default=desk.PORT)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--again", action="store_true")
    a = ap.parse_args()
    if a.repeat < 1 or a.max_calls < 1:
        ap.error("--repeat and --max-calls start at 1")
    if a.mode == "fast":
        return fast()
    if a.mode == "score":
        desk.serve(a.set_ or "first", a.who, a.port)
        return 0
    if a.mode == "judge" and a.set_:
        asyncio.run(judge.check(a.set_, a.again) if a.check else judge.tune(a.set_))
        print("\n" + "\n".join(scored.words(scored.trust(judge.version()))))
        return 0
    if a.mode != "quick" and len(a.names) != 1:
        ap.error(f"{a.mode} needs the name of one run")
    cases = load(a.names if a.mode == "quick" else None, held_back=a.held_back or a.mode != "quick")
    if a.mode == "pick":
        rows = scored.make(a.set_ or "first", scored.finished(cases, _folder(a.names[0])), a.trips)
        print(f"{len(rows)} trips from {len({x['case']['id'] for x in rows})} requests are ready to score: python -m evals score --set {a.set_ or 'first'}")
        return 0
    if a.mode == "judge":
        asyncio.run(judge.run(cases, _folder(a.names[0])))
        return 0
    if a.mode == "quick":
        sys.path.insert(0, str(a.app.resolve()))
        from .run import run
        out = asyncio.run(run(cases, a.label, a.app.resolve(), a.plan, a.fresh, ROOT.parent / "data" / "eval_world.db", a.repeat, a.max_calls))
    else:
        out = _folder(a.names[0])
        if not any(trace.file(out, c["id"]).exists() for c in cases if c.get("held_back")):  # a run without held-back cases isn't missing them
            cases = [c for c in cases if not c.get("held_back")]
    now, then, page = report.write(cases, out, _folder(a.against) if a.against else None, a.repeat)
    _said(now, then, page)
    worse = report.regressions(now, then) if then else []
    print("".join(f"worse: {w}\n" for w in worse), end="")
    return 1 if worse or now["missing"] or now["kept_limits"] < now["cases"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
