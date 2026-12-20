"""Trip evals.

  python -m evals fast                         checks on saved trips: no AI, no keys, seconds
  python -m evals quick [case ...] [options]   real AI on recorded research
  python -m evals report RUN [--against RUN]   compare two runs

Options for quick: --plan (the whole trip, not only reading and route), --held-back (before a deploy), --label NAME,
--app PATH (another version of the app), --fresh (repeat what's done), --against RUN.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import checks, report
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


def main() -> int:
    ap = argparse.ArgumentParser(prog="evals", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["fast", "quick", "report"])
    ap.add_argument("names", nargs="*")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--held-back", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--label", default="now")
    ap.add_argument("--against")
    ap.add_argument("--app", type=Path, default=ROOT.parent)
    a = ap.parse_args()
    if a.mode == "fast":
        return fast()
    cases = load(a.names if a.mode == "quick" else None, held_back=a.held_back or a.mode == "report")
    if a.mode == "quick":
        sys.path.insert(0, str(a.app.resolve()))
        from .run import run
        out = asyncio.run(run(cases, a.label, a.app.resolve(), a.plan, a.fresh, ROOT.parent / "data" / "eval_world.db"))
    else:
        out = ROOT / "runs" / a.names[0]
    now, then, page = report.write(cases, out, ROOT / "runs" / a.against if a.against else None)
    print(f"\n{now['kept_limits']}/{now['cases']} kept every hard limit" + (f" (before: {then['kept_limits']}/{then['cases']})" if then else "")
          + f", {now['overall']}% of checks passed\n{page}")
    worse = report.regressions(now, then) if then else []
    print("".join(f"worse: {w}\n" for w in worse), end="")
    return 1 if worse or now["kept_limits"] < now["cases"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
