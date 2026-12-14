"""The planning graph.

    destination → prepare ─(Send per research step that isn't reused)→ run_step ─┐
                       └──────────────(nothing to run)────────────────────────────┴→ compose → narrate → END

Progress events keep the format the UI already understands: (step, status, message, label).
Emit is passed in `config["configurable"]["emit"]`.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from backend.app import llm, planner
from backend.app.models import StopRequest, TripPlan, TripRequest
from mcp_servers.common.geocode import geocode

from .agents.composer import compose_plan
from .agents.narrator import narrate
from .agents.research import Step, dump_results, steps_for
from .state import TripState

log = logging.getLogger("travel.graph")


def _emit(config: RunnableConfig):
    return config["configurable"]["emit"]


async def destination(state: TripState, config: RunnableConfig) -> dict:
    emit, req = _emit(config), state["request"]
    month = planner._month(req)
    stop_reqs = req.stop_list()
    await emit("destination", "running", "Choosing destination", "Choosing destination")
    suggestion = None
    if not stop_reqs:
        per_pp = req.budget_inr // req.travelers // (req.days or 3) if req.budget_inr else None
        top = planner.suggest_destinations(month, req.interests, per_pp, top=1)[0]
        stop_reqs = [StopRequest(place=f"{top['place']}, {top['state']}")]
        suggestion = f"Suggested {top['name']} — {'; '.join(top['reasons'][:2])}"
    nights = planner.allocate_nights(stop_reqs, req.days)
    origin_p, *stop_ps = await asyncio.gather(geocode(req.origin), *(geocode(s.place) for s in stop_reqs))
    await emit("destination", "done", suggestion or (f"{origin_p.label} → " + " → ".join(p.label for p in stop_ps)
                                                       + f" · {sum(nights)} nights"), "Choosing destination")
    return {"month": month, "stop_reqs": stop_reqs, "nights": nights, "origin_p": origin_p, "stop_ps": stop_ps,
            "suggestion": suggestion}


async def prepare(state: TripState, config: RunnableConfig) -> dict:
    """Announce the step count and carry over results the parent plan already has."""
    emit = _emit(config)
    steps = steps_for(state)
    prev = state.get("prev_results") or {}
    total = len(steps) + 2 + (1 if llm.available() else 0)  # + destination, budget, [AI summary]
    await emit("__meta__", "running", str(total), "meta")
    reused = {s.cache: prev[s.cache] for s in steps if s.cache in prev}
    for s in steps:
        if s.cache in reused:
            await emit(s.key, "done", f"{s.summarize(reused[s.cache])} (reused)", s.label)
    return {"results": reused, "reused": list(reused)}


def fan_out(state: TripState) -> list[Send] | str:
    have = state.get("results") or {}
    todo = [s for s in steps_for(state) if s.cache not in have]
    return [Send("run_step", {"step": s}) for s in todo] or "compose"


async def run_step(payload: dict[str, Step], config: RunnableConfig) -> dict:
    emit, s = _emit(config), payload["step"]
    await emit(s.key, "running", s.label, s.label)
    try:
        result = await s.make()
        await emit(s.key, "done", s.summarize(result), s.label)
        return {"results": {s.cache: result}}
    except Exception as e:  # one failing source must not sink the plan
        await emit(s.key, "error", f"Couldn't finish: {e}"[:200], s.label)
        return {"results": {}}


async def compose(state: TripState, config: RunnableConfig) -> dict:
    emit = _emit(config)
    await emit("budget", "running", "Building itinerary & budget", "Building itinerary & budget")
    plan, extras = compose_plan(state)
    req = state["request"]
    await emit("budget", "done", f"Estimated ₹{plan.total_cost.low_inr:,}–{plan.total_cost.high_inr:,} for {req.travelers}",
               "Building itinerary & budget")
    return {"plan": plan, "extras": extras}


async def narrate_node(state: TripState, config: RunnableConfig) -> dict:
    emit, plan = _emit(config), state["plan"]
    label = "Writing your trip summary"
    await emit("ai", "running", label, label)
    try:
        plan.ai = await narrate(plan)
        await emit("ai", "done", plan.ai.overview[:140] or "Summary ready", label)
    except Exception as e:  # the plan is still good without the AI layer
        log.warning("narrator failed: %s", e)
        await emit("ai", "warn", "AI summary unavailable right now — the plan below is complete", label)
    return {"plan": plan}


def after_compose(state: TripState) -> str:
    return "narrate" if llm.available() else END


def build_plan_graph():
    g = StateGraph(TripState)
    g.add_node("destination", destination)
    g.add_node("prepare", prepare)
    g.add_node("run_step", run_step)
    g.add_node("compose", compose)
    g.add_node("narrate", narrate_node)
    g.add_edge(START, "destination")
    g.add_edge("destination", "prepare")
    g.add_conditional_edges("prepare", fan_out, ["run_step", "compose"])
    g.add_edge("run_step", "compose")
    g.add_conditional_edges("compose", after_compose, ["narrate", END])
    g.add_edge("narrate", END)
    return g.compile()


_graph = None


def plan_graph():
    global _graph
    if _graph is None:
        _graph = build_plan_graph()
    return _graph


async def run_plan(req: TripRequest, emit, *, prev_results: dict[str, Any] | None = None, parent: str | None = None,
                   day_overrides=None) -> tuple[TripPlan, dict[str, Any]]:
    state = await plan_graph().ainvoke(
        {"request": req, "prev_results": prev_results or {}, "parent": parent, "day_overrides": day_overrides or [], "results": {}},
        config={"configurable": {"emit": emit}, "recursion_limit": 50},
    )
    extras = dict(state["extras"])
    extras["results"] = dump_results(state.get("results") or {})  # PlanStore keeps this apart, for refine
    extras["reused_steps"] = len(state.get("reused") or [])
    return state["plan"], extras
