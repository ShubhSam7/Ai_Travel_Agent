"""Transit Architect: scores each route option for fatigue, writes the trade-offs, and picks the option the plan
uses per leg (Cheapest unless another clearly suits this traveller and costs at most ~1.6x).

Deterministic fatigue first; one LLM pass for the call and the notes. Legs it already judged (same from/to) are
kept while their options stay the same, so a reorder or a changed travel day only asks about what is new."""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from backend.app import money, planner, prompts
from backend.app.models import Mode, RouteOption
from mcp_servers.common.geocode import norm

from .common import judge, short, strip_lead, think
from .research import by_key, chain

MAX_COST_RATIO = 1.6
LONG_MIN = 12 * 60


class LegCall(BaseModel):
    leg: int
    choose: int = 0
    notes: list[str] = Field(default_factory=list)


class TransitJudgement(BaseModel):
    legs: list[LegCall] = Field(default_factory=list)
    thought: str = ""


def fatigue(opt: RouteOption) -> int:
    """0 easy … 10 brutal: hours on the move, changes, and nights spent on a bus or a late arrival."""
    minutes = planner.total_minutes(opt)
    score = minutes / 90 + max(len(opt.legs) - 2, 0)
    for leg in opt.legs:
        m = re.match(r"\D*(\d{1,2}):\d\d", leg.depart or "")
        overnight = m and int(m.group(1)) >= 19 and (leg.duration_min or 0) >= 360
        if overnight and leg.mode is Mode.bus:
            score += 2  # sleeper buses: little real sleep
        if "late" in (leg.notes or "").lower():
            score += 1
    return min(10, round(score))


def _avoids_long(state: dict[str, Any]) -> bool:
    words = " ".join((state.get("intent_brief") or {}).get("dealbreakers") or []).lower()
    return any(w in words for w in ("overnight", "long", "bus", "tiring", "exhaust"))


def leg_facts(state: dict[str, Any]) -> list[dict[str, Any]]:
    res, ch, n = by_key(state), chain(state), state["request"].travelers
    out = []
    for i in range(len(ch) - 1):
        opts: list[RouteOption] = res.get(f"leg{i}") or []
        out.append({
            "leg": i, "key": f"{ch[i][1].label}→{ch[i + 1][1].label}",
            "from": short(ch[i][1].label), "to": short(ch[i + 1][1].label),
            "options": [{"label": o.label, "modes": "+".join(x.mode.value for x in o.legs),
                         "hours": round(planner.total_minutes(o) / 60, 1), "fatigue": fatigue(o),
                         "group_cost": planner.group_cost(o, n).mid,
                         **({"via": o.via, "why": o.note} if o.via else {})} for o in opts],
        })
    return out


def default_choice(leg: dict[str, Any], avoid_long: bool) -> int:
    opts = leg["options"]
    # A gateway route that costs about the same and saves half a working day is what a local would take.
    for i, o in enumerate(opts):
        if o.get("via") and o["hours"] <= opts[0]["hours"] - 4 and o["group_cost"] <= (opts[0]["group_cost"] or 1) * MAX_COST_RATIO:
            return i
    if not opts or not avoid_long or opts[0]["hours"] * 60 <= LONG_MIN:
        return 0
    cheap = opts[0]["group_cost"] or 1
    ok = [i for i, o in enumerate(opts) if o["group_cost"] <= cheap * MAX_COST_RATIO]
    return min(ok, key=lambda i: (opts[i]["fatigue"], opts[i]["group_cost"]))


def valid_choice(leg: dict[str, Any], choose: int) -> bool:
    opts = leg["options"]
    return 0 <= choose < len(opts) and opts[choose]["group_cost"] <= (opts[0]["group_cost"] or 1) * MAX_COST_RATIO


def uses_mode(opt: dict[str, Any], mode: str) -> bool:
    """Is this a "flight" / "train" / "bus" / "cab" option? (cab+flight+cab is a flight; only all-cab is a cab)."""
    modes = set(opt["modes"].split("+"))
    if mode == "flight":
        return "flight" in modes
    if mode == "train":
        return "train" in modes and "flight" not in modes
    if mode == "bus":
        return "bus" in modes and not modes & {"train", "flight"}
    return modes <= {mode, "walk"}


def apply_prefs(legs: list[dict[str, Any]], prefs: list[Any]) -> None:
    """The traveller's explicit transport wish decides the option, whatever it costs (the critic then reports the
    budget). Where no option has it, `unmet` says so instead of pretending."""
    for p in prefs:
        for x in legs if p.leg == "all" else legs[:1] if p.leg == "outbound" else legs[-1:]:
            if p.via:
                want = norm(p.via.split(",")[0])
                match = [i for i, o in enumerate(x["options"]) if o.get("via") and want in norm(o["via"])]
                what = f"route via {p.via.split(',')[0]}" + (f" ({p.mode.value}, then {p.then.value})" if p.mode and p.then else "")
            elif p.mode:
                match, what = [i for i, o in enumerate(x["options"]) if uses_mode(o, p.mode.value)], p.mode.value
            else:
                continue
            x["forced"], x["unmet"] = bool(match), None if match else what
            if match:
                x["choose"] = min(match, key=lambda i: x["options"][i]["group_cost"])


async def transit(state: dict[str, Any], config: RunnableConfig) -> dict[str, Any]:
    legs = leg_facts(state)
    prev = {x["key"]: x for x in (state.get("transit_report") or {}).get("legs", [])}
    prev = {x["key"]: prev[x["key"]] for x in legs if x["key"] in prev and prev[x["key"]]["options"] == x["options"]}
    if all(x["key"] in prev for x in legs) and prev:
        return {}  # nothing new to judge
    avoid = _avoids_long(state)
    for x in legs:
        x["choose"], x["notes"] = default_choice(x, avoid), []
    todo = [x for x in legs if x["key"] not in prev and len(x["options"]) > 1]
    brief = state.get("intent_brief") or {}
    j, req = None, state["request"]
    if todo:
        j = await judge("transit", prompts.TRANSIT, json.dumps({
            "pace": brief.get("pace"), "budget": brief.get("budget_note"), "dealbreakers": brief.get("dealbreakers"),
            "travelers": req.travelers, "mission": (state.get("missions") or {}).get("transit"),
            "legs": [{k: x[k] for k in ("leg", "from", "to", "options")} for x in todo]}, ensure_ascii=False), TransitJudgement)
    calls = {c.leg: c for c in (j.legs if j else [])}
    overruled = False  # the model's own sentence is only used when the plan really does what it says
    for x in legs:
        if x["key"] in prev:
            x["choose"], x["notes"] = prev[x["key"]]["choose"], prev[x["key"]]["notes"]
        elif c := calls.get(x["leg"]):
            if valid_choice(x, c.choose):
                x["choose"] = c.choose
            elif c.choose != x["choose"]:
                overruled = True
            x["notes"] = [money.not_yet(strip_lead(n, o["label"])[:160], req.budget_inr) for n, o in zip(c.notes, x["options"])]
    before = [x["choose"] for x in legs]
    apply_prefs(legs, state["request"].route_prefs)
    overruled = overruled or before != [x["choose"] for x in legs]
    unmet = [f"no {x['unmet']} found for {x['from']}→{x['to']}" for x in legs if x.get("unmet")]
    picked = [f"{x['from']}→{x['to']}: {x['options'][x['choose']]['label']}" for x in legs if x["options"]]
    hard = [x for x in legs if x["options"] and x["options"][x["choose"]]["fatigue"] >= 7]
    vias = [("" if i == x["choose"] else "A faster option if the budget allows: ") + o["why"]
            for x in legs for i, o in enumerate(x["options"])
            if o.get("via") and (i == x["choose"] or o["hours"] < x["options"][x["choose"]]["hours"])]
    said = money.not_yet(j.thought, req.budget_inr) if j else ""
    thought = (said if said and not overruled and not unmet else
               "Routes set — " + "; ".join(picked[:4]) + (f". {len(hard)} long, tiring leg(s) to watch." if hard else ".")
               + (f" Asked for, but {'; '.join(unmet)}." if unmet else ""))
    if vias and not any(o["via"] in thought for x in legs for o in x["options"] if o.get("via")):
        thought = f"{thought.rstrip('. ')}. {vias[0]}"  # always say it, whoever wrote the sentence
    entry = await think(config, "transit", thought, legs=len(legs))
    return {"transit_report": {"legs": legs}, "reasoning_log": [entry]}
