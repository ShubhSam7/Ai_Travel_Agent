"""Scores for a run, next to an earlier one: what failed, which stage is responsible, what it cost."""

from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path
from typing import Any

from . import checks, judge, scored, trace
from .cases import ROOT


def runs_in(run: Path) -> int:
    """How many times the cases of this run were meant to run: the most any case has."""
    return max((int(m[1]) for f in run.glob("*.json") if (m := re.fullmatch(r".+\.(\d+)", f.stem))), default=1)


def _verdict(passed: int, done: int, wanted: int) -> str:
    if 0 < passed < done:
        return "unsteady"
    return "unfinished" if done < wanted else "pass" if passed else "fail"


def score(cases: list[dict[str, Any]], run: Path, repeat: int = 1) -> dict[str, Any]:
    """One row per case, over all its runs. A case keeps its limits only when every run did. Runs left without AI by a free limit don't count."""
    rows, missing, repeat = [], [], max(repeat, runs_in(run))
    quality = _quality(run)
    for c in cases:
        done = {n: t for n in range(1, repeat + 1) if (f := trace.file(run, c["id"], n)).exists() and not trace.cut_short(t := json.loads(f.read_text()))}
        if not done:
            missing.append(c["id"])
            continue
        each = [checks.run(c, t) for t in done.values()]
        found, passed = [x for xs in each for x in xs], sum(not any(x.hard and not x.ok for x in xs) for xs in each)
        first, verdict = checks.blame(found), _verdict(passed, len(done), repeat)
        shows = next(t for t, xs in zip(done.values(), each) if first is None or first in xs)  # the run the blame is about
        ai, tools = [a for t in done.values() for a in t.get("ai", [])], [x for t in done.values() for x in t.get("tools", [])]
        mine = [q for n in done if (q := quality["trips"].get(trace.file(run, c["id"], n).stem))]
        wrote = {frozenset(a["model"] for a in t.get("ai", []) if a.get("model") and a["role"] in ("reasoner", "extractor")) for t in done.values()}
        rows.append({
            "case": c["id"], "kind": c["kind"], "text": c["text"], "ok": verdict == "pass", "verdict": verdict, "passed": passed, "runs": len(done), "wanted": repeat, "mixed": len(wrote) > 1,
            "quality": round(sum(mine) / len(mine), 1) if mine else None, "judged": len(mine), "checks": [x.dump() for x in found],
            "blame": first.dump() if first else None, "route": [p["name"] for p in shows.get("route", [])] or shows.get("route_error", ""),
            "decisions": [f"{d['agent']}: {d['decision']}" for d in shows.get("decisions", [])][:8], "evidence": len(shows.get("evidence", [])),
            "cost": {"ai_calls": len(ai), "failed_ai_calls": sum(not a["ok"] for a in ai), "tokens": sum((a.get("in") or 0) + (a.get("out") or 0) for a in ai),
                     "lookups": len(tools), "live_lookups": sum(not x["recorded"] for x in tools), "seconds": sum(t.get("plan_s") or t.get("route_s") or 0 for t in done.values())},
            "models": sorted({a["model"] for a in ai if a.get("model")}), "prompts": sorted({f"{a['role']}:{a['prompt']}" for a in ai}), "version": ", ".join(sorted({t.get("version", "?") for t in done.values()}))})
    by: dict[str, list[bool]] = {}
    for r in rows:
        for x in r["checks"]:
            by.setdefault(x["stage"], []).append(x["ok"])
    n, trips = max(len(rows), 1), max(sum(r["runs"] for r in rows), 1)
    marks = [r["quality"] for r in rows if r["quality"] is not None]
    return {
        "run": run.name, "version": ", ".join(sorted({v for r in rows for v in r["version"].split(", ")})), "cases": len(rows), "kept_limits": sum(r["ok"] for r in rows),
        "repeat": repeat, "trips": sum(r["runs"] for r in rows), "missing": missing, "verdicts": {v: [r["case"] for r in rows if r["verdict"] == v] for v in ("pass", "unsteady", "fail", "unfinished")},
        "quality": round(sum(marks) / len(marks), 1) if marks else None, "judge": quality["judge"], "judge_hidden": quality["hidden"], "judge_words": quality["words"],
        "overall": round(100 * sum(sum(x["ok"] for x in r["checks"]) / max(len(r["checks"]), 1) for r in rows) / n),
        "stages": {s: {"score": round(100 * sum(by[s]) / len(by[s])), "checks": len(by[s])} for s in checks.STAGES if s in by},
        "blamed": {s: k for s in checks.STAGES if (k := sum(bool(r["blame"] and r["blame"]["stage"] == s) for r in rows))},
        "cost": {k: round(sum(r["cost"][k] for r in rows) / trips, 1) for k in ("ai_calls", "failed_ai_calls", "tokens", "lookups", "live_lookups", "seconds")},
        "models": sorted({m for r in rows for m in r["models"]}), "prompts": sorted({p for r in rows for p in r["prompts"]}), "rows": rows}


def _quality(run: Path) -> dict[str, Any]:
    """The AI judge's average per trip. Held back while the owner is still scoring trips from this run, so it can't sway them."""
    now = judge.version()
    trips = {k: sum(x["score"] for x in r["scores"].values()) / len(r["scores"]) for k, r in judge.saved(run / "judge.json").get(now, {}).get("trips", {}).items()}
    waiting = scored.blind(run.name) if trips else None
    return {"judge": now if trips else None, "trips": {} if waiting else trips, "hidden": waiting, "words": scored.words(scored.trust(now))}


def regressions(now: dict, then: dict) -> list[str]:
    """What must not get worse before a deploy."""
    old = {r["case"]: r for r in then["rows"]}
    out = [f"{r['case']}: {_was(old[r['case']])}, now {r['blame']['why']}" for r in now["rows"] if r["case"] in old and r["passed"] / r["runs"] < old[r["case"]]["passed"] / old[r["case"]]["runs"]]
    for s, v in now["stages"].items():
        was = then["stages"].get(s, {}).get("score")
        if was is not None and v["score"] < was - 3:
            out.append(f"{s}: {was} → {v['score']}")
    return out


def _was(r: dict) -> str:
    return "used to keep its limits" if r["passed"] == r["runs"] else f"used to keep its limits {r['passed']} times out of {r['runs']}"


def quality_drops(now: dict, then: dict | None) -> list[str]:
    """A warning only: it never fails a release, and never excuses a broken limit."""
    old = {r["case"]: r["quality"] for r in then["rows"]} if then else {}
    return [f"{r['case']}: {old[r['case']]} → {r['quality']} of 5" for r in now["rows"] if r["quality"] is not None and old.get(r["case"]) is not None and r["quality"] <= old[r["case"]] - 1]


CSS = """:root{--bg:#f7f8fa;--card:#fff;--ink:#131a26;--mut:#5a6577;--line:#dde2ea;--bad:#b4232f;--ok:#12734a;--acc:#1d5fd0}
@media(prefers-color-scheme:dark){:root{--bg:#0b101b;--card:#141b2a;--ink:#edf1f8;--mut:#9aa6ba;--line:#283247;--bad:#ff8c95;--ok:#62d3a0;--acc:#7cb3ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,sans-serif}main{max-width:980px;margin:auto;padding:32px 16px 80px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 10px}p{margin:4px 0}.m{color:var(--mut)}.x{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line)}th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.bad{color:var(--bad)}.ok{color:var(--ok)}
article{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0}article h3{margin:0;font-size:16px}ul{margin:6px 0;padding-left:20px}"""


SAID = {"pass": "Kept", "fail": "Broke a limit", "unsteady": "Unsteady", "unfinished": "Not finished"}


def _table(now: dict, then: dict | None) -> str:
    """Every case on one line: how often it kept its limits, and next to it what the judge thinks."""
    e = lambda s: html.escape(str(s))  # noqa: E731
    old = {r["case"]: r for r in then["rows"]} if then else {}
    rate = lambda r: f"{r['passed']}/{r['runs']}" + (f" ({r['wanted'] - r['runs']} to run)" if r["runs"] < r["wanted"] else "") if r else "–"  # noqa: E731
    mark = lambda r: r["quality"] if r and r["quality"] is not None else "–"  # noqa: E731
    order = ["fail", "unsteady", "unfinished", "pass"]
    rows = "".join(f"<tr><td>{e(r['case'])}</td><td class={'ok' if r['ok'] else 'bad'}>{SAID[r['verdict']]}</td>{f'<td class=n>{rate(old.get(r["case"]))}</td>' if then else ''}<td class=n>{rate(r)}</td>"
                   f"{f'<td class=n>{mark(old.get(r["case"]))}</td>' if then else ''}<td class=n>{mark(r)}</td></tr>" for r in sorted(now["rows"], key=lambda r: order.index(r["verdict"])))
    rows += "".join(f"<tr><td>{e(c)}</td><td class=bad>Not run</td>{'<td class=n>–</td>' if then else ''}<td class=n>0/{now['repeat']}</td>{'<td class=n>–</td>' if then else ''}<td class=n>–</td></tr>" for c in now["missing"])
    head = "<th class=n>Kept before</th><th class=n>Kept now</th><th class=n>Quality before</th><th class=n>Quality now</th>" if then else "<th class=n>Kept its limits</th><th class=n>Quality of 5</th>"
    why = f"<p class=m>The judge's scores are hidden until the owner has scored the set “{e(now['judge_hidden'])}”.</p>" if now["judge_hidden"] else ""
    if mixed := [r["case"] for r in now["rows"] if r["mixed"]]:
        why += f"<p class=m>A free limit ran out on the way, so another AI model wrote some of the runs of {e(', '.join(mixed))}. Part of what looks unsteady may be that change.</p>"
    return f"<h2>How steady each request is</h2><p class=m>A release needs every hard limit kept every time. Quality comes from the AI judge and only warns.</p>{why}<div class=x><table><tr><th>Request</th><th>Result</th>{head}</tr>{rows}</table></div>"


def page(now: dict, then: dict | None) -> str:
    e = lambda s: html.escape(str(s))  # noqa: E731
    was = lambda f: f"<td class=n>{f(then)}</td>" if then else ""  # noqa: E731
    head = f"<tr><th></th>{f'<th class=n>{e(then["run"])}</th>' if then else ''}<th class=n>{e(now['run'])}</th></tr>"
    row = lambda name, f: f"<tr><td>{name}</td>{was(f)}<td class=n>{f(now)}</td></tr>"  # noqa: E731
    stages = [s for s in checks.STAGES if s in now["stages"] or (then and s in then["stages"])]
    got = lambda r, s: f"{r['stages'][s]['score']}%" if s in r["stages"] else "–"  # noqa: E731
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Trip evals: {e(now['run'])}</title><style>{CSS}</style><main>",
           f"<h1>Trip evals</h1><p class=m>{dt.date.today():%d %b %Y} · version {e(now['version'])}{f' against {e(then["version"])}' if then else ''} · {now['cases']} requests</p>",
           "<h2>Results</h2><div class=x><table>", head, row(f"<b>Requests that kept every hard limit{', every time' if now['repeat'] > 1 else ''}</b>", lambda r: f"<b>{r['kept_limits']} of {r['cases']}</b>"),
           row("Runs per request", lambda r: r["repeat"]), row("Trip quality, by the AI judge (only a warning)", lambda r: f"{r['quality']} of 5" if r["quality"] is not None else "–"),
           row("All checks passed", lambda r: f"{r['overall']}%"), *(row(f"&nbsp;&nbsp;{s}", lambda r, s=s: got(r, s)) for s in stages),
           row("AI calls per trip", lambda r: r["cost"]["ai_calls"]), row("Tokens per trip", lambda r: f"{r['cost']['tokens']:,.0f}"),
           row("Seconds per trip", lambda r: r["cost"]["seconds"]), row("Lookups per trip (live)", lambda r: f"{r['cost']['lookups']} ({r['cost']['live_lookups']})"), "</table></div>"]
    out.append("<h2>Which stage to fix first</h2><ul>" + ("".join(f"<li><b>{e(s)}</b>: responsible for {k} of the {now['cases']} requests with a problem</li>" for s, k in now["blamed"].items()) or "<li>No failures.</li>") + "</ul>")
    if then and (worse := regressions(now, then)):
        out.append("<h2 class=bad>Got worse</h2><ul>" + "".join(f"<li>{e(w)}</li>" for w in worse) + "</ul>")
    out.append(_table(now, then))
    if drops := quality_drops(now, then):
        out.append("<h2>Quality to look at</h2><p class=m>The AI judge scored these at least 1 point lower than before. This is a warning, not a failure.</p><ul>" + "".join(f"<li>{e(d)}</li>" for d in drops) + "</ul>")
    out.append("<h2>Can the AI judge be trusted?</h2><ul>" + "".join(f"<li>{e(w)}</li>" for w in now["judge_words"]) + "</ul>")
    out.append("<h2>Every request</h2>")
    old = {r["case"]: r for r in then["rows"]} if then else {}
    path = lambda r: " → ".join(r["route"]) if isinstance(r["route"], list) else r["route"]  # noqa: E731
    for r in sorted(now["rows"], key=lambda r: (r["ok"], r["blame"] is None)):
        bad: dict[str, list[dict]] = {}
        for x in r["checks"]:
            if not x["ok"]:
                bad.setdefault(f"{x['stage']}: {x['name']}", []).append(x)
        often = lambda xs, r=r: f" In {len(xs)} of {r['runs']} runs." if r["runs"] > 1 else ""  # noqa: E731
        out.append(f"<article><h3><span class={'ok' if r['passed'] == r['runs'] else 'bad'}>{SAID[r['verdict']]}{f' {r["passed"]}/{r["runs"]}' if r['wanted'] > 1 else ''}</span> · {e(r['case'])}</h3><p class=m>“{e(r['text'])}”</p><p>{e(path(r))}</p>"
                   + (f"<p class=m>Before: {e(path(old[r['case']]))}{'' if old[r['case']]['ok'] else ' (broke a limit)'}</p>" if r["case"] in old else "")
                   + ("<ul>" + "".join(f"<li><b class={'bad' if xs[0]['hard'] else ''}>{e(k)}</b>. {e(xs[0]['why'])}{often(xs)} <span class=m>[{e(xs[0]['category'])}]</span></li>" for k, xs in bad.items()) + "</ul>" if bad else "") + "</article>")
    out.append(f"<h2>Versions</h2><p class=m>Models: {e(', '.join(now['models']) or 'not recorded')}<br>Prompts: {e(', '.join(now['prompts']))}</p></main></html>")
    return "".join(out)


def write(cases: list[dict], run: Path, against: Path | None, repeat: int = 1) -> tuple[dict, dict | None, Path]:
    now, then = score(cases, run, repeat), score(cases, against) if against else None
    out = ROOT / "reports" / f"{dt.date.today():%Y-%m-%d}-{run.name}"
    out.parent.mkdir(exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps({"now": now, "then": then, "worse": regressions(now, then) if then else [], "quality_drops": quality_drops(now, then)}, ensure_ascii=False, indent=1))
    out.with_suffix(".html").write_text(page(now, then))
    return now, then, out.with_suffix(".html")
