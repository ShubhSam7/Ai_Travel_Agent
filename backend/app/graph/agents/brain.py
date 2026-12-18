"""Travel Brain: reads what the traveller really wants (vibe, must-haves, dealbreakers, pace, budget), briefs the
three subagents, proposes a route when the request names no destination, and applies the Reality Critic's fixes
in the one revision the graph allows.

The geocoding and night allocation stay in graph.py's `brain` node; this module is the reasoning around it.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from backend.app import prompts
from backend.app.models import TripRequest

from .common import judge, short


class Missions(BaseModel):
    scout: str = ""
    transit: str = ""
    stays: str = ""


class IntentBrief(BaseModel):
    vibe: str = ""
    must_haves: list[str] = Field(default_factory=list)
    dealbreakers: list[str] = Field(default_factory=list)
    pace: str = ""
    budget_note: str = ""
    missions: Missions = Field(default_factory=Missions)
    route: list[str] = Field(default_factory=list)
    thought: str = ""


def _dna(req: TripRequest) -> dict[str, Any]:
    return req.traveler_dna or {}


def fallback_brief(req: TripRequest) -> IntentBrief:
    """What the form alone says, for when AI is off or the call fails."""
    dna = _dna(req)
    pace = {"relaxed": "relaxed", "moderate": "balanced", "packed": "fast"}.get(req.pace.value, "balanced")
    budget = ""
    if req.budget_inr:
        days = req.days or 3
        budget = f"₹{req.budget_inr // max(req.travelers, 1) // days:,} per person per day"
    dislikes = [str(d) for d in dna.get("dislikes") or []][:5]
    return IntentBrief(
        vibe=", ".join(req.interests[:3]) or "a balanced first trip",
        must_haves=[s.place for s in req.stop_list()][:5], dealbreakers=dislikes, pace=pace, budget_note=budget,
        missions=Missions(scout="Check the season and pick the best sights for the interests",
                          transit="Find the cheapest sensible route for each leg",
                          stays="Shortlist clean, well-placed stays within budget"),
    )


def request_facts(req: TripRequest, candidates: list[dict] | None = None) -> str:
    data: dict[str, Any] = {
        "request": req.model_dump(mode="json", exclude={"traveler_dna"}, exclude_none=True),
        "saved_preferences": _dna(req) or None,
    }
    if candidates:
        data["CANDIDATES"] = [{"place": f"{c['place']}, {c['state']}", "why": c["reasons"][:2]} for c in candidates]
    return json.dumps(data, ensure_ascii=False, default=str)


async def read_intent(req: TripRequest, candidates: list[dict] | None = None) -> IntentBrief:
    base = fallback_brief(req)
    got = await judge("brain", prompts.BRAIN + "\n" + prompts.language_rule(req.description),
                      request_facts(req, candidates), IntentBrief, max_tokens=700)
    if got is None:
        return base
    # Keep the model's reading, but never lose what the form said.
    got.dealbreakers = list(dict.fromkeys([*got.dealbreakers, *base.dealbreakers]))[:6]
    got.pace = got.pace or base.pace
    got.vibe = got.vibe or base.vibe
    for k in ("scout", "transit", "stays"):
        if not getattr(got.missions, k):
            setattr(got.missions, k, getattr(base.missions, k))
    # ~2 days per stop at least: a 5-day trip gets 2 places, not 3 rushed ones.
    room = max(1, min(3, (req.days or 4) // 2))
    got.route = [r for r in got.route if isinstance(r, str) and r.strip()][:room] if not req.stop_list() else []
    return got


def brief_thought(brief: IntentBrief, stops: list[str]) -> str:
    if brief.thought:
        return brief.thought
    bits = [f"Reading this as {brief.vibe}" if brief.vibe else "Reading the request"]
    if stops:
        bits.append(f"via {' → '.join(short(s) for s in stops)}")
    if brief.dealbreakers:
        bits.append(f"avoiding {', '.join(brief.dealbreakers[:2])}")
    return ", ".join(bits) + "."


# ---------------------------------------------------------------- revise (the critic's one loop)

def revise(state: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Apply the critic's fixes. Returns the state update and what was done (for the reasoning log).
    No tool calls here: a reorder only changes which legs the research step then fetches."""
    adj = dict(state.get("adjustments") or {})
    upd: dict[str, Any] = {"revision_count": (state.get("revision_count") or 0) + 1}
    done: list[str] = []
    for issue in state.get("critic_feedback") or []:
        fix = issue.get("fix") or {}
        if issue.get("severity") != "critical" or not fix:
            continue
        action = fix.get("action")
        if action == "cheapest_legs" and not adj.get("cheapest_legs"):
            adj["cheapest_legs"] = True
            done.append("switched every leg to its cheapest option")
        elif action == "rest_after_long_transit" and not adj.get("rest_after_long_transit"):
            adj["rest_after_long_transit"] = True
            done.append("kept the evenings after long journeys free and the next mornings light")
        elif action == "avoid_stay" and fix.get("name"):
            adj["avoid_stays"] = sorted({*adj.get("avoid_stays", []), fix["name"]})
            done.append(f"swapped out {fix['name']}")
        elif action == "reorder" and "stop_ps" not in upd:
            order: list[int] = fix["order"]
            stop_reqs, stop_ps, nights = state["stop_reqs"], state["stop_ps"], state["nights"]
            upd["stop_reqs"] = [stop_reqs[i] for i in order]
            upd["stop_ps"] = [stop_ps[i] for i in order]
            upd["nights"] = [nights[i] for i in order]
            upd["request"] = state["request"].model_copy(update={"stops": upd["stop_reqs"], "destination": None})
            done.append("reordered the stops to stop backtracking: " + " → ".join(p.name for p in upd["stop_ps"]))
    upd["adjustments"] = adj
    return upd, done
