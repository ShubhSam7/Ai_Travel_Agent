"""Run cases through the app the way a visitor would: read the words, settle the request, choose the route, plan the trip.

Works on any version of the app (`--app PATH`), using only functions every version has, so before and after are comparable.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from . import checks, trace
from .cases import ROOT
from .world import world

TODAY = dt.date(2026, 12, 20)  # "new year" must mean the same thing next month
PAUSE_S = 6                    # the free AI tiers count tokens per minute
LIMIT_WAITS_S = (65, 180, 300)  # for a per-minute limit or a busy provider; still out after these, the round stops
RUNS = ROOT / "runs"


def version(app: Path) -> str:
    git = lambda *a: subprocess.run(["git", "-C", str(app), *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    return git("rev-parse", "--short", "HEAD") + ("+edits" if git("status", "--porcelain", "--", "backend", "mcp_servers", "data") else "")


def fingerprint(app: Path) -> str:
    """The code that makes the trips. Changes to these evals don't count, so a long round can carry on after one."""
    parts = ["backend", "mcp_servers", "data"]
    git = lambda *a: subprocess.run(["git", "-C", str(app), *a], capture_output=True, text=True).stdout  # noqa: E731
    return hashlib.sha256((git("rev-parse", *(f"HEAD:{p}" for p in parts)) + git("status", "--porcelain", "--", *parts) + git("diff", "HEAD", "--", *parts)).encode()).hexdigest()[:12]


async def one(case: dict[str, Any], full: bool) -> dict[str, Any]:
    from backend.app.graph import graph as G
    from backend.app.graph.agents.intake import intake
    from backend.app.models import ChatMessage, TripRequest

    c, start = case["confirmed"], time.perf_counter()
    t: dict[str, Any] = {"case": case["id"], "text": case["text"], "events": [], "decisions": [], "draft": None}
    clock = lambda: round(time.perf_counter() - start, 1)  # noqa: E731

    async def emit(step, status, message, label=None):
        if not step.startswith("__"):
            t["events"].append({"t": clock(), "step": step, "status": status, "message": message[:300]})

    async def think(entry):
        t["decisions"].append({"t": clock(), "agent": entry["agent"], "decision": entry["thought"]})

    stops, interests, brief = [], [], None
    try:
        r = (await intake([ChatMessage(role="user", content=case["text"])], today=TODAY)).model_dump(mode="json")
        t |= {"draft": r["request"], "brief": r.get("brief"), "questions": r["questions"], "reply": r["reply"]}
        stops, interests, brief = r["request"]["stops"], r["request"]["interests"], r.get("brief")
    except Exception as e:  # noqa: BLE001 — a failed stage is a result here
        t["read_error"] = f"{type(e).__name__}: {e}"[:300]
    t["read_s"] = clock()

    body = {"origin": c["origin"], "start_date": c["start"], "days": c["days"], "travelers": c["people"], "stops": stops,
            "interests": interests, "description": case["text"]}
    if budget := (t.get("draft") or {}).get("budget_inr"):  # the landing page sends the budget it read, too
        body["budget_inr"] = budget
    if brief and "brief" in TripRequest.model_fields:
        body["brief"] = brief
    req, config = TripRequest.model_validate(body), {"configurable": {"emit": emit, "think": think}}
    full = full or bool(case.get("refuse"))  # the app refuses with a reason and other ideas, after looking for a way
    try:
        got = await G.brain({"request": req}, config)
        if no := got.get("cannot"):
            t["refused"] = no["why"]
        t["origin_place"] = trace.place(got["origin_p"])
        t["route"] = [trace.place(p, s.place) for p, s in zip(got["stop_ps"], got["stop_reqs"])]
        req = got["request"]
    except Exception as e:  # noqa: BLE001
        t["route_error"] = str(e)[:300]
    t["route_s"] = clock()

    if full and "route" in t:
        try:
            plan, extras = await G.run_plan(req, emit, think=think)
            raw = plan.model_dump(mode="json")
            t |= {"plan": trace.slim(raw), "evidence": trace.evidence(raw), "map": await _map(plan, extras)}
        except Exception as e:  # noqa: BLE001
            t["plan_error"] = f"{type(e).__name__}: {e}"[:300]
        t["plan_s"] = clock()
        if "plan" in t and case.get("look_up"):
            t["found"] = await _look_up(plan, case["look_up"])
        if "plan" in t and case.get("then"):
            await asyncio.sleep(PAUSE_S)
            t["chat"] = await _then(plan, extras, case["then"]["say"], emit, think)
        t["plan_s"] = clock()
    return t


async def _map(plan: Any, extras: dict[str, Any]) -> dict[str, Any]:
    from backend.app import atlas

    return trace.drawn(await atlas.atlas(plan, extras.get("origin")))


async def _look_up(plan: Any, name: str) -> list[dict[str, str]]:
    """The pages the chat would lean on when asked about a place."""
    from backend.app.graph.agents import chat

    said = await chat.run_tool(plan, "web_search", {"query": name, "place": name})
    return [{"title": m[1], "url": m[2], "text": m[3]} for m in re.finditer(r"^(.*?) <(https?://[^>]+)>: ?(.*)$", said, re.M)]


async def _then(plan: Any, extras: dict[str, Any], say: str, emit: Any, think: Any) -> dict[str, Any]:
    """One chat message on the finished trip, and the new version it leads to."""
    from backend.app.graph import graph as G
    from backend.app.graph.agents import chat, refine
    from backend.app.graph.agents.research import load_results
    from backend.app.models import RefinePatch

    out: dict[str, Any] = {"say": say, "reply": "", "changed": False}
    try:
        patch = None
        async for ev in chat.chat_turn(plan, [], say):
            if ev["type"] == "proposal":
                patch = RefinePatch.model_validate(ev["patch"])
            elif ev["type"] == "done":
                out["reply"] = ev["content"]
        if patch:
            new, more = await G.run_plan(refine.apply_patch(plan.request, patch), emit, prev_results=load_results(extras["results"]), parent="x", think=think)
            out |= {"changed": True, "plan": trace.slim(new.model_dump(mode="json")), "map": await _map(new, more)}
    except Exception as e:  # noqa: BLE001 — a failed stage is a result here
        out["error"] = f"{type(e).__name__}: {e}"[:300]
    return out


def _spent(add: int = 0) -> int:
    """AI calls these evals made in the last 24 hours, over every command. The live site uses the same free daily limits."""
    f, now = RUNS / "calls.json", dt.datetime.now().timestamp()
    rows = [r for r in (json.loads(f.read_text()) if f.exists() else []) if r[0] > now - 86400]
    if add:
        f.parent.mkdir(parents=True, exist_ok=True)
        trace.save(f, rows := [*rows, [now, add]])
    return sum(n for _, n in rows)


async def run(cases: list[dict[str, Any]], label: str, app: Path, full: bool, fresh: bool, save_world: Path, repeat: int = 1, max_calls: int = 150) -> Path:
    """Trace every case into runs/<label>/, `repeat` times, each run in its own file. Every case gets its first run before any
    gets a second. Stopping is safe: the same command carries on with what's missing."""
    logging.disable(logging.CRITICAL)
    from backend.app.config import get_settings

    s = get_settings()
    s.railradar_api_key = s.serpapi_api_key = s.scrapecreators_api_key = None  # small monthly quotas: kept for real travellers
    out, ver, app_is = RUNS / label, version(app), fingerprint(app)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(c, n) for n in range(1, repeat + 1) for c in cases]
    todo = [(c, n) for c, n in jobs if fresh or not _done(trace.file(out, c["id"], n), full or bool(c.get("refuse")))]
    kept = [trace.file(out, c["id"], n) for c, n in jobs if (c, n) not in todo]
    if other := _other_version(kept, ver, app_is):
        raise SystemExit(f"runs/{label} holds trips made by another version ({other}). Use a new --label or --fresh, so one pass rate isn't about two versions.")
    if len(todo) < len(jobs):
        print(f"{len(jobs) - len(todo)} of {len(jobs)} runs already done in runs/{label} (--fresh to repeat them)")
    for i, (case, n) in enumerate(todo):
        for wait in (PAUSE_S if i else 0, *LIMIT_WAITS_S):
            if (spent := _spent()) >= max_calls:
                print(f"Stopped: {spent} AI calls in the last 24 hours (--max-calls {max_calls}), {len(todo) - i} runs to go. The rest is for the live site. The same command carries on later.")
                return out
            await asyncio.sleep(wait)
            tools: list[dict] = []
            ai: list[dict] = []
            with world(save_world, tools), trace.ai_calls(ai):
                t = await one(case, full)
            t |= {"version": ver, "app": app_is, "run": n, "when": dt.datetime.now().isoformat(timespec="seconds"), "tools": tools, "ai": ai}
            _spent(sum(1 if a.get("ok") else 2 for a in ai))  # a failed call was tried twice
            if not trace.cut_short(t):
                break
        else:
            print(f"The free AI is used up or too busy, {len(todo) - i} runs to go. The same command carries on later (daily limits come back within a day).")
            break
        trace.save(trace.file(out, case["id"], n), t)
        bad = [c for c in checks.run(case, t) if not c.ok]
        first = checks.blame(bad)
        where = " → ".join(p["name"] for p in t.get("route", [])) or t.get("route_error", "")
        print(f"{'ok  ' if not bad else 'FAIL' if first.hard else 'weak'} {case['id']:<20}{f'{n}/{repeat}' if repeat > 1 else '':<5}{t.get('plan_s', t['route_s']):6.1f}s  {where[:90]}"
              + (f"\n       {first.stage}: {first.name} ({first.why[:140]})" if first else ""), flush=True)
    return out


def _done(f: Path, full: bool) -> bool:
    """A failure is a result too: trying again until it works would hide an unsteady case. Only a run without AI is repeated."""
    if not f.exists():
        return False
    t = json.loads(f.read_text())
    return not trace.cut_short(t) and (not full or any(k in t for k in ("plan", "plan_error", "route_error")))


def _other_version(files: list[Path], ver: str, app_is: str) -> str | None:
    for f in files:
        t = json.loads(f.read_text())
        if t["app"] != app_is if "app" in t else t.get("version") != ver:
            return t.get("version", "?")
    return None
