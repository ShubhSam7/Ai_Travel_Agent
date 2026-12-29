"""One eval run as a structured record: what was asked, what each stage decided, what it looked up, what the AI calls cost.

Decisions are the app's own one-line summaries. A model's private reasoning is never asked for or kept, and neither are keys.
Nothing in the app changes for this: the recorder wraps the AI call and the app's progress events from outside, so the same
code can trace an older version of the app too.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

NO_AI = {"RateLimitError", "ServiceUnavailableError", "InternalServerError"}  # both providers were out or busy: the app went on without AI


def file(run: Path, case: str, n: int = 1) -> Path:
    """Where one run of a case is kept. The first keeps the plain name, so older runs still count."""
    return run / (f"{case}.json" if n == 1 else f"{case}.{n}.json")


def save(f: Path, data: Any) -> None:
    """Whole or not at all: stopping halfway must not leave a broken file."""
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    tmp.replace(f)


def cut_short(t: dict[str, Any]) -> bool:
    """A free limit ran out on the way, so this says nothing about how good the planner is."""
    return any(a.get("error") in NO_AI for a in t.get("ai", []))


@contextmanager
def ai_calls(into: list[dict[str, Any]]):
    """Record model, prompt version, tokens, time and fallback for every AI call. Never the text."""
    from backend.app import llm

    real = llm._call

    async def call(**params: Any) -> Any:
        system = next((m["content"] for m in params.get("messages", []) if m["role"] == "system"), "")
        rec: dict[str, Any] = {"role": params.get("model"), "prompt": hashlib.sha256(re.sub(r"\d", "", str(system).split("Current draft:")[0]).encode()).hexdigest()[:8], "ok": False}
        start = time.perf_counter()
        try:
            r = await real(**params)
            use = getattr(r, "usage", None)
            rec |= {"ok": True, "model": getattr(r, "model", None), "in": getattr(use, "prompt_tokens", None), "out": getattr(use, "completion_tokens", None)}
            return r
        except BaseException as e:  # the app's own time limit cancels a slow call
            rec["error"] = type(e).__name__
            raise
        finally:
            rec["ms"] = round((time.perf_counter() - start) * 1000)
            into.append(rec)
    llm._call = call
    try:
        yield
    finally:
        llm._call = real


def place(p: Any, typed: str = "") -> dict[str, Any]:
    return {"name": p.name, "state": p.state, "lat": round(p.lat, 3), "lon": round(p.lon, 3), **({"typed": typed} if typed and typed != p.name else {})}


def evidence(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The sources the trip leaned on, numbered so a claim or a judge can point at one."""
    rows, seen = [], set()
    for s in plan["stops"]:
        found = [(x.get("source_url"), x.get("text")) for x in s.get("insights", [])] + [(x.get("url"), x.get("title")) for x in s.get("web_finds", [])]
        for url, text in [*found, (s.get("guide_url"), f"Travel guide: {s['name']}")]:
            if url and url not in seen:
                seen.add(url)
                rows.append({"id": f"e{len(rows) + 1}", "stop": s["name"], "url": url, "text": str(text or "")[:300]})
    return rows


def _amounts(x: Any) -> set[int]:
    if isinstance(x, dict):
        return set().union(*(_amounts(v) for v in x.values())) if x else set()
    if isinstance(x, list):
        return set().union(*(_amounts(v) for v in x)) if x else set()
    return {int(x)} if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 100 else set()


def typical(low: int, high: int) -> int:
    """The one total the app shows for a price range, to the nearest ₹10."""
    return (low + high + 10) // 20 * 10


def drawn(atlas: dict[str, Any]) -> dict[str, Any]:
    """What the 3D view is given to draw, without the road lines."""
    return {"origin": atlas.get("origin"), "segments": [{k: s.get(k) for k in ("leg", "mode", "from", "to", "a", "b")} for s in atlas["segments"]]}


def slim(plan: dict[str, Any]) -> dict[str, Any]:
    """The parts of a finished trip the checks read."""
    people, ai = max(plan["request"].get("travelers") or 1, 1), plan.get("ai") or {}
    amounts = _amounts({k: plan.get(k) for k in ("total_cost", "cost_breakdown", "legs", "stops", "days")} | {"b": plan["request"].get("budget_inr")})
    low, high = plan["total_cost"]["low_inr"], plan["total_cost"]["high_inr"]
    if budget := plan["request"].get("budget_inr"):
        amounts.add(abs(budget - typical(low, high)))
    amounts |= {low // people, high // people, (low + high) // 2, (low + high) // 2 // people}
    for leg in plan["legs"]:
        for o in leg["options"]:
            c = [sum((x.get("cost") or {}).get(k, 0) for x in o["legs"]) for k in ("low_inr", "high_inr")]
            amounts |= {*c, *(x * people for x in c)}
    return {
        "request": {k: plan["request"].get(k) for k in ("travelers", "days", "budget_inr", "start_date")},
        "stops": [{"name": s["name"], "nights": s["nights"], "arrive": s.get("arrive"), "lat": s["lat"], "lon": s["lon"],
                   "activities": [a["name"] for a in s.get("activities", [])][:12], "stay": s.get("stay_pick"),
                   "links": [{"title": w.get("title"), "url": w.get("url"), "text": w.get("snippet") or ""} for w in s.get("web_finds") or []]} for s in plan["stops"]],
        "legs": [{"from_name": g["from_name"], "to_name": g["to_name"], "date": g.get("date"), "chosen": g.get("chosen") or 0,
                  "depart_day": g.get("depart_day"), "arrive_day": g.get("arrive_day"),
                  "depart_time": g.get("depart_time"), "arrive_time": g.get("arrive_time"), "options": [{"label": o["label"], "group_cost": o.get("group_cost"), "legs": [{"mode": x["mode"], "from": x.get("from_place"), "to": x.get("to_place"), "operator": x.get("operator"), "notes": x.get("notes"), "duration_min": x.get("duration_min"), "cost": x.get("cost")} for x in o["legs"]]}
                              for o in g["options"]]} for g in plan["legs"]],
        "days": [{"date": d.get("date"), "title": d["title"], "items": d["items"]} for d in plan["days"]],
        "total_cost": plan["total_cost"], "review": plan.get("review"), "warnings": plan.get("warnings") or [],
        "overview": ai.get("overview", ""), "amounts": sorted(amounts),
        "notes": [str(x.get("note") or x.get("text") or "") if isinstance(x, dict) else str(x)
                  for k in ("day_notes", "top_tips", "watch_outs", "savings") for x in ai.get(k) or []],
        "ideas": [i["text"] for i in plan.get("ideas") or []],
        "day_notes": {str(n["day"]): n["note"] for n in ai.get("day_notes") or []}, "tips": [x["text"] for x in ai.get("top_tips") or []],
        "watch_outs": ai.get("watch_outs") or [], "language": ai.get("language"),
    }
