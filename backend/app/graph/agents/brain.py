"""Travel Brain: reads what the traveller really wants (vibe, must-haves, dealbreakers, pace, budget), briefs the
three subagents, proposes a route when the request names no destination, and applies the Reality Critic's fixes
in the one revision the graph allows.

The geocoding and night allocation stay in graph.py's `brain` node; this module is the reasoning around it.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from backend.app import money, places, prompts
from backend.app.regions import Region, settle
from backend.app.models import TripRequest

from . import critic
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
    region: Region | None = None  # where they asked to go; every place of a proposed route must be inside it
    route: list[str] = Field(default_factory=list)
    thought: str = ""
    understood: bool = True  # False = the AI couldn't read the request, so only the form's fields are known


def _dna(req: TripRequest) -> dict[str, Any]:
    return req.traveler_dna or {}


def _region(req: TripRequest, read: Region | None) -> Region | None:
    """Where the trip must stay. A brief the traveller has checked is final: if they removed the region, it's gone."""
    return req.brief.region if req.brief else settle(read, req.description)


def fallback_brief(req: TripRequest) -> IntentBrief:
    """What the form alone says, for when AI is off or the call fails."""
    dna = _dna(req)
    pace = {"relaxed": "relaxed", "moderate": "balanced", "packed": "fast"}.get(req.pace.value, "balanced")
    budget = ""
    if req.budget_inr:
        days = req.days or 3
        budget = f"₹{req.budget_inr // max(req.travelers, 1) // days:,} per person per day"
    asked = req.brief.must_haves if req.brief else []
    dislikes = [*(req.brief.avoid if req.brief else []), *(str(d) for d in dna.get("dislikes") or [])][:6]
    return IntentBrief(
        vibe=", ".join(req.interests[:3]) or "a balanced first trip",
        understood=False, region=_region(req, None),
        must_haves=[*asked, *(s.place for s in req.stop_list())][:6], dealbreakers=dislikes, pace=pace, budget_note=budget,
        missions=Missions(scout="Check the season and pick the best sights for the interests",
                          transit="Find the cheapest sensible route for each leg",
                          stays="Shortlist clean, well-placed stays within budget"),
    )


def request_facts(req: TripRequest, candidates: list[dict] | None = None, problem: str = "") -> str:
    data: dict[str, Any] = {
        "request": req.model_dump(mode="json", exclude={"traveler_dna"}, exclude_none=True),
        "saved_preferences": _dna(req) or None,
    }
    if candidates:
        data["SEASON_HINTS"] = [{"place": f"{c['place']}, {c['state']}", "why": c["reasons"][:2]} for c in candidates]
    if problem:
        data["FIX_THIS"] = problem
    return json.dumps(data, ensure_ascii=False, default=str)


async def read_intent(req: TripRequest, candidates: list[dict] | None = None, problem: str = "") -> IntentBrief:
    base = fallback_brief(req)
    got = await judge("brain", prompts.BRAIN + "\n" + prompts.language_rule(req.description),
                      request_facts(req, candidates, problem), IntentBrief, max_tokens=1200)
    if got is None:
        return base
    # Keep the model's reading, but never lose what the form said.
    if req.brief:
        got.must_haves = list(dict.fromkeys([*req.brief.must_haves, *got.must_haves]))[:8]
    got.dealbreakers = list(dict.fromkeys([*got.dealbreakers, *base.dealbreakers]))[:6]
    got.understood, got.region = True, _region(req, got.region)
    got.pace = got.pace or base.pace
    got.vibe = got.vibe or base.vibe
    for k in ("scout", "transit", "stays"):
        if not getattr(got.missions, k):
            setattr(got.missions, k, getattr(base.missions, k))
    # ~2 days per stop at least: a 5-day trip gets 2 places, not 3 rushed ones.
    room = max(1, min(3, (req.days or 4) // 2))
    got.route = [r for r in got.route if isinstance(r, str) and r.strip()][:room] if not req.stop_list() else []
    return got


async def propose_route(req: TripRequest, candidates: list[dict], lookup: places.Lookup) -> tuple[IntentBrief, list[tuple[str, Any]]]:
    """(the brief, [origin, *stops] placed on the map) for a request that names no stops. Every stop is inside the
    region asked for: a route that strays is sent back once with the reason, and what still strays is left out.
    Raises ValueError when nothing is left. The trip is never moved somewhere the traveller didn't ask for."""
    said = _region(req, None)
    hints = [c for c in candidates if not said or c["state"] in said.states][:5]
    problem, best = "", None
    for _ in range(2):
        intent = await read_intent(req, hints, problem)
        home, *placed = await places.resolve_trip([req.origin, *intent.route], lookup)
        if home[1] is None:
            raise ValueError(f"Could not find a place called {req.origin!r}")
        found = [(n, p) for n, p in placed if p]
        region = intent.region
        inside = [(n, p) for n, p in found if not region or region.holds(p, n)]
        if best is None or len(inside) > len(best[1]) - 1:
            best = (intent, [home, *inside])
        if not intent.understood or (inside and len(inside) == len(found)):
            break
        outside = [p.label for n, p in found if (n, p) not in inside]
        unknown = [n for n, p in placed if not p]
        problem = " ".join(filter(None, [
            f"These are outside {region.name} ({', '.join(region.states)}): {', '.join(outside)}. Use only places inside it." if outside else "",
            f"These were not found on the map: {', '.join(unknown)}. Use well-known towns." if unknown else "",
            "" if placed else "You gave no route. Give 1-3 places."]))
    intent, placed = best
    if len(placed) > 1:
        return intent, placed
    if not intent.understood and (req.description or "").strip():
        raise ValueError("The trip AI is busy, so I couldn't read your request properly. Please try again in a minute.")
    if intent.region:
        raise ValueError(f"I couldn't find a route inside {intent.region.name}. Try naming one or two places you'd like to see there.")
    top = next(iter(hints), None)  # nothing was asked for, so the best of the season is a fair suggestion
    if top is None:
        raise ValueError("I couldn't choose a destination. Try naming a place or a region.")
    name = f"{top['place']}, {top['state']}"
    return intent, [placed[0], (name, await lookup(name))]


def region_note(stops: list[Any]) -> str:
    """Say which town stands in for a region the traveller named."""
    picked = [f"{p.name} as the base for {p.region}" for p in stops if p.region]
    return f" Using {' and '.join(picked)}." if picked else ""


def brief_thought(brief: IntentBrief, stops: list[str], budget: int | None = None) -> str:
    if thought := money.not_yet(brief.thought, budget):
        return thought
    bits = [f"Reading this as {brief.vibe}" if brief.vibe else "Reading the request"]
    if stops:
        bits.append(f"via {' → '.join(short(s) for s in stops)}")
    if brief.dealbreakers:
        bits.append(f"avoiding {', '.join(brief.dealbreakers[:2])}")
    return ", ".join(bits) + "."


# ---------------------------------------------------------------- revise (the critic's one loop)

async def revise(state: dict[str, Any], lookup: places.Lookup | None = None) -> tuple[dict[str, Any], list[str]]:
    """Apply the critic's fixes. Returns the state update and what was done (for the reasoning log).
    A stop in the wrong place is looked up again in the trip's own state. `refetch` then sends the graph back
    through research, which only runs what's new: that stop's weather, stays and sights, and the legs touching it."""
    adj = {**(state.get("adjustments") or {}), "refetch": False}
    upd: dict[str, Any] = {"revision_count": (state.get("revision_count") or 0) + 1}
    done: list[str] = []
    stop_reqs, stop_ps, nights = list(state["stop_reqs"]), list(state["stop_ps"]), list(state["nights"])
    order: list[int] | None = None
    for issue in state.get("critic_feedback") or []:
        fix = issue.get("fix") or {}
        if issue.get("severity") != "critical" or not fix:
            continue
        action = fix.get("action")
        if action == "cheapest_legs" and not adj.get("cheapest_legs"):
            adj["cheapest_legs"] = True
            done.append("switched every leg to its cheapest option")
        elif action == "fit_dates" and not adj.get("fit_dates"):
            adj["fit_dates"] = True
            done.append("looked for routes that get you home by your last day")
        elif action == "rest_after_long_transit" and not adj.get("rest_after_long_transit"):
            adj["rest_after_long_transit"] = True
            done.append("kept the evenings after long journeys free and the next mornings light")
        elif action == "avoid_stay" and fix.get("name"):
            adj["avoid_stays"] = sorted({*adj.get("avoid_stays", []), fix["name"]})
            done.append(f"swapped out {fix['name']}")
        elif action == "reresolve":
            i = fix["index"]
            others = [p for j, p in enumerate(stop_ps) if j != i]
            found = await places.reresolve(fix["name"], stop_ps[i], others, lookup)
            if not found:
                done.append(f"couldn't find a better match for {fix['name']}, so it's flagged to check")
                continue
            used, p = found
            stop_reqs[i], stop_ps[i] = stop_reqs[i].model_copy(update={"place": used}), p
            adj["refetch"] = True
            done.append(f"moved {p.title} to {p.state}, where the rest of the trip is")
        elif action == "reorder":
            order = fix["order"]
    if adj["refetch"] and (found_order := critic.better_order(state["origin_p"], stop_ps)):
        order = found_order[0]  # only now, with every stop in its real place, does the order mean something
    if adj.get("fit_dates") or adj.get("cheapest_legs"):  # the new routes may be long ones, and nobody checks a third time
        adj["rest_after_long_transit"] = True
    if order:
        stop_reqs, stop_ps, nights = ([xs[i] for i in order] for xs in (stop_reqs, stop_ps, nights))
        adj["refetch"] = True
        done.append("reordered the stops to stop backtracking: " + " → ".join(p.title for p in stop_ps))
    if adj["refetch"]:
        upd |= {"stop_reqs": stop_reqs, "stop_ps": stop_ps, "nights": nights,
                "request": state["request"].model_copy(update={"stops": stop_reqs, "destination": None})}
    upd["adjustments"] = adj
    return upd, done
