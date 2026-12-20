"""Scores for a run, next to an earlier one: what failed, which stage is responsible, what it cost."""

from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Any

from . import checks
from .cases import ROOT


def score(cases: list[dict[str, Any]], run: Path) -> dict[str, Any]:
    rows = []
    for c in cases:
        f = run / f"{c['id']}.json"
        if not f.exists():
            continue
        t = json.loads(f.read_text())
        found = checks.run(c, t)
        first = checks.blame(found)
        ai, tools = t.get("ai", []), t.get("tools", [])
        rows.append({
            "case": c["id"], "kind": c["kind"], "text": c["text"], "ok": not any(x.hard and not x.ok for x in found), "checks": [x.dump() for x in found],
            "blame": first.dump() if first else None, "route": [p["name"] for p in t.get("route", [])] or t.get("route_error", ""),
            "decisions": [f"{d['agent']}: {d['decision']}" for d in t.get("decisions", [])][:8], "evidence": len(t.get("evidence", [])),
            "cost": {"ai_calls": len(ai), "failed_ai_calls": sum(not a["ok"] for a in ai), "tokens": sum((a.get("in") or 0) + (a.get("out") or 0) for a in ai),
                     "lookups": len(tools), "live_lookups": sum(not x["recorded"] for x in tools), "seconds": t.get("plan_s") or t.get("route_s") or 0},
            "models": sorted({a["model"] for a in ai if a.get("model")}), "prompts": sorted({f"{a['role']}:{a['prompt']}" for a in ai}), "version": t.get("version", "?")})
    by: dict[str, list[bool]] = {}
    for r in rows:
        for x in r["checks"]:
            by.setdefault(x["stage"], []).append(x["ok"])
    n = max(len(rows), 1)
    return {
        "run": run.name, "version": ", ".join(sorted({r["version"] for r in rows})), "cases": len(rows), "kept_limits": sum(r["ok"] for r in rows),
        "overall": round(100 * sum(sum(x["ok"] for x in r["checks"]) / max(len(r["checks"]), 1) for r in rows) / n),
        "stages": {s: {"score": round(100 * sum(by[s]) / len(by[s])), "checks": len(by[s])} for s in checks.STAGES if s in by},
        "blamed": {s: k for s in checks.STAGES if (k := sum(bool(r["blame"] and r["blame"]["stage"] == s) for r in rows))},
        "cost": {k: round(sum(r["cost"][k] for r in rows) / n, 1) for k in ("ai_calls", "failed_ai_calls", "tokens", "lookups", "live_lookups", "seconds")},
        "models": sorted({m for r in rows for m in r["models"]}), "prompts": sorted({p for r in rows for p in r["prompts"]}), "rows": rows}


def regressions(now: dict, then: dict) -> list[str]:
    """What must not get worse before a deploy."""
    old = {r["case"]: r for r in then["rows"]}
    out = [f"{r['case']}: used to keep its limits, now {r['blame']['why']}" for r in now["rows"] if not r["ok"] and old.get(r["case"], {}).get("ok")]
    for s, v in now["stages"].items():
        was = then["stages"].get(s, {}).get("score")
        if was is not None and v["score"] < was - 3:
            out.append(f"{s}: {was} → {v['score']}")
    return out


CSS = """:root{--bg:#f7f8fa;--card:#fff;--ink:#131a26;--mut:#5a6577;--line:#dde2ea;--bad:#b4232f;--ok:#12734a;--acc:#1d5fd0}
@media(prefers-color-scheme:dark){:root{--bg:#0b101b;--card:#141b2a;--ink:#edf1f8;--mut:#9aa6ba;--line:#283247;--bad:#ff8c95;--ok:#62d3a0;--acc:#7cb3ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,sans-serif}main{max-width:980px;margin:auto;padding:32px 16px 80px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 10px}p{margin:4px 0}.m{color:var(--mut)}.x{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line)}th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.bad{color:var(--bad)}.ok{color:var(--ok)}
article{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0}article h3{margin:0;font-size:16px}ul{margin:6px 0;padding-left:20px}"""


def page(now: dict, then: dict | None) -> str:
    e = lambda s: html.escape(str(s))  # noqa: E731
    was = lambda f: f"<td class=n>{f(then)}</td>" if then else ""  # noqa: E731
    head = f"<tr><th></th>{f'<th class=n>{e(then["run"])}</th>' if then else ''}<th class=n>{e(now['run'])}</th></tr>"
    row = lambda name, f: f"<tr><td>{name}</td>{was(f)}<td class=n>{f(now)}</td></tr>"  # noqa: E731
    stages = [s for s in checks.STAGES if s in now["stages"] or (then and s in then["stages"])]
    got = lambda r, s: f"{r['stages'][s]['score']}%" if s in r["stages"] else "–"  # noqa: E731
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Trip evals: {e(now['run'])}</title><style>{CSS}</style><main>",
           f"<h1>Trip evals</h1><p class=m>{dt.date.today():%d %b %Y} · version {e(now['version'])}{f' against {e(then["version"])}' if then else ''} · {now['cases']} requests</p>",
           "<h2>Results</h2><div class=x><table>", head, row("<b>Trips that kept every hard limit</b>", lambda r: f"<b>{r['kept_limits']} of {r['cases']}</b>"),
           row("All checks passed", lambda r: f"{r['overall']}%"), *(row(f"&nbsp;&nbsp;{s}", lambda r, s=s: got(r, s)) for s in stages),
           row("AI calls per trip", lambda r: r["cost"]["ai_calls"]), row("Tokens per trip", lambda r: f"{r['cost']['tokens']:,.0f}"),
           row("Seconds per trip", lambda r: r["cost"]["seconds"]), row("Lookups per trip (live)", lambda r: f"{r['cost']['lookups']} ({r['cost']['live_lookups']})"), "</table></div>"]
    out.append("<h2>Which stage to fix first</h2><ul>" + ("".join(f"<li><b>{e(s)}</b>: responsible for {k} of the {now['cases']} requests with a problem</li>" for s, k in now["blamed"].items()) or "<li>No failures.</li>") + "</ul>")
    if then and (worse := regressions(now, then)):
        out.append("<h2 class=bad>Got worse</h2><ul>" + "".join(f"<li>{e(w)}</li>" for w in worse) + "</ul>")
    out.append("<h2>Every request</h2>")
    old = {r["case"]: r for r in then["rows"]} if then else {}
    path = lambda r: " → ".join(r["route"]) if isinstance(r["route"], list) else r["route"]  # noqa: E731
    for r in sorted(now["rows"], key=lambda r: (r["ok"], r["blame"] is None)):
        bad = [x for x in r["checks"] if not x["ok"]]
        out.append(f"<article><h3><span class={'ok' if r['ok'] else 'bad'}>{'Kept' if r['ok'] else 'Broke a limit'}</span> · {e(r['case'])}</h3><p class=m>“{e(r['text'])}”</p><p>{e(path(r))}</p>"
                   + (f"<p class=m>Before: {e(path(old[r['case']]))}{'' if old[r['case']]['ok'] else ' (broke a limit)'}</p>" if r["case"] in old else "")
                   + ("<ul>" + "".join(f"<li><b class={'bad' if x['hard'] else ''}>{e(x['stage'])}: {e(x['name'])}</b>. {e(x['why'])} <span class=m>[{e(x['category'])}]</span></li>" for x in bad) + "</ul>" if bad else "") + "</article>")
    out.append(f"<h2>Versions</h2><p class=m>Models: {e(', '.join(now['models']) or 'not recorded')}<br>Prompts: {e(', '.join(now['prompts']))}</p></main></html>")
    return "".join(out)


def write(cases: list[dict], run: Path, against: Path | None) -> tuple[dict, dict | None, Path]:
    now, then = score(cases, run), score(cases, against) if against else None
    out = ROOT / "reports" / f"{dt.date.today():%Y-%m-%d}-{run.name}"
    out.parent.mkdir(exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps({"now": now, "then": then, "worse": regressions(now, then) if then else []}, ensure_ascii=False, indent=1))
    out.with_suffix(".html").write_text(page(now, then))
    return now, then, out.with_suffix(".html")
