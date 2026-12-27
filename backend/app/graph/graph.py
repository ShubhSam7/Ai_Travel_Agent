"""The planning graph: a Travel Brain, parallel research, three judging subagents and a Reality Critic.

    brain → prepare ─(Send per research step not yet done)→ run_step ─┐
                 └──────────────(nothing to run)────────────────────┴→ gather ─┬→ scout   ─┐
                                                                               ├→ transit ─┼→ synthesize → critic
                                                                               └→ stays   ─┘                  │
      ┌──────────────────────────── approve ─────────────────────────────────────────────────────────────────┤
      └→ narrate → END            revise (once) → synthesize, or → prepare when the stops were reordered ←──┘

    A long journey moves the days after it. When synthesize finds a leg leaving on another day than it was searched
    for, that leg goes back through run_step for the real day before the critic sees the plan.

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

from backend.app import ideas, llm, places, planner, roads
from backend.app.models import StopRequest, TripPlan, TripRequest
from mcp_servers.common.geocode import geocode

from .agents import brain as brain_agent
from .agents import critic as critic_agent
from .agents.common import think
from .agents.composer import compose_plan
from .agents.narrator import narrate
from .agents.research import Step, closed_roads, dump_results, leg_date, steps_for
from .agents.scout import scout
from .agents.stays import curator
from .agents.transit import transit
from .state import TripState

log = logging.getLogger("travel.graph")
NARRATE_TIMEOUT_S = 30  # the plan is complete without its summary; don't hold it back for a stuck model


def _emit(config: RunnableConfig):
    return config["configurable"]["emit"]


async def _place_all(names: list[str]) -> list[tuple[str, Any]]:
    """Every place of the trip, resolved together: a region becomes a base town near the other stops, and no stop
    strays into another state. Raises for a place nobody can find."""
    placed = await places.resolve_trip(names, geocode)
    if missing := [n for n, p in placed if p is None]:
        raise ValueError(f"Could not find a place called {missing[0]!r}")
    return placed


async def brain(state: TripState, config: RunnableConfig) -> dict:
    """Read the intent and brief the subagents; place the stops (proposing a route when none was given)."""
    emit, req = _emit(config), state["request"]
    month = planner._month(req)
    stop_reqs = req.stop_list()
    await emit("destination", "running", "Choosing destination", "Choosing destination")
    suggestion = None
    if stop_reqs:
        intent, (home, *placed) = await asyncio.gather(
            brain_agent.read_intent(req), _place_all([req.origin, *(s.place for s in stop_reqs)]))
    else:
        per_pp = req.budget_inr // req.travelers // (req.days or 3) if req.budget_inr else None
        candidates = planner.suggest_destinations(month, req.interests, per_pp, top=99)
        intent, (home, *placed) = await brain_agent.propose_route(req, candidates, geocode)
        stop_reqs = [StopRequest(place=n) for n, _ in placed]
        suggestion = f"Suggested {' → '.join(p.title for _, p in placed)}" + (f" — {intent.vibe}" if intent.vibe else "")
    origin_p, stop_ps = home[1], [p for _, p in placed]
    renamed = [s.model_copy(update={"place": n}) for s, (n, _) in zip(stop_reqs, placed)]
    # A proposed route, or a place pinned down better than typed, becomes the trip's own: a later "drop Shoja"
    # has a Shoja to drop, and a later version doesn't have to find Konkan again.
    if not req.stop_list() or renamed != stop_reqs:
        stop_reqs = renamed
        req = req.model_copy(update={"stops": stop_reqs})
    nights = planner.allocate_nights(stop_reqs, req.days)
    await emit("destination", "done", suggestion or (f"{origin_p.label} → " + " → ".join(p.label for p in stop_ps)
                                                       + f" · {sum(nights)} nights"), "Choosing destination")
    cannot = await roads.cannot(req, origin_p, stop_ps, nights, month)
    entry = await think(config, "brain", brain_agent.brief_thought(intent, [p.label for p in stop_ps], req.budget_inr).rstrip(". ") + "." + brain_agent.region_note(stop_ps)
                        + (f" {cannot['why']}." if cannot else ""),
                        missions=intent.missions.model_dump())
    return {"request": req, "month": month, "stop_reqs": stop_reqs, "nights": nights, "origin_p": origin_p, "stop_ps": stop_ps, "cannot": cannot,
            "suggestion": suggestion, "traveler_dna": req.traveler_dna or {},
            "intent_brief": intent.model_dump(exclude={"missions", "route", "thought", "understood"}),
            "missions": intent.missions.model_dump(), "revision_count": 0, "adjustments": {},
            "leg_dates": [], "date_rounds": 0, "reasoning_log": [entry]}


async def prepare(state: TripState, config: RunnableConfig) -> dict:
    """Announce the step count and carry over results the parent plan already has."""
    if state.get("revision_count"):
        return {"leg_dates": []}  # the critic moved or reordered stops: fan_out fetches only what that changed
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
    return [Send("run_step", {"step": s}) for s in todo] or "gather"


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


async def gather(state: TripState) -> dict:
    """Research done: the three subagents start from here, in parallel."""
    return {}


async def synthesize(state: TripState, config: RunnableConfig) -> dict:
    emit = _emit(config)
    await emit("budget", "running", "Building itinerary & budget", "Building itinerary & budget")
    plan, extras = compose_plan(state, await closed_roads(state))
    req = state["request"]
    dates = [lg.date for lg in plan.legs]
    if moved := [i for i, d in enumerate(dates) if d != leg_date(state, i)]:
        # Each round settles at least one more leg (a leg's day depends only on the legs before it). The cap is for
        # trips that go through the same two places twice, where a pick can flip back and forth.
        rounds = state.get("date_rounds") or 0
        if rounds < 2 * len(dates):
            prev = state.get("prev_results") or {}
            known = {s.cache: prev[s.cache] for s in _leg_steps({**state, "leg_dates": dates}) if s.cache in prev}
            return {"plan": None, "leg_dates": dates, "date_rounds": rounds + 1, "results": known}
        for i in moved:
            lg = plan.legs[i]
            plan.warnings.append(f"Check that {lg.from_name.split(',')[0]} to {lg.to_name.split(',')[0]} runs on "
                                 f"{lg.date:%a %d %b} before booking: we couldn't confirm it for that day.")
    await emit("budget", "done", f"Estimated ₹{plan.total_cost.low_inr:,}–{plan.total_cost.high_inr:,} for {req.travelers}",
               "Building itinerary & budget")
    return {"plan": plan, "extras": extras}


def _leg_steps(state: dict) -> list[Step]:
    return [s for s in steps_for(state) if s.key.startswith("leg")]


def after_synthesize(state: TripState) -> list[Send] | str:
    if state["plan"] is not None:
        return "critic"
    have = state.get("results") or {}
    return [Send("run_step", {"step": s}) for s in _leg_steps(state) if s.cache not in have] or "gather"


async def critic(state: TripState, config: RunnableConfig) -> dict:
    plan, revised = state["plan"], bool(state.get("revision_count"))
    issues = critic_agent.review(plan, state)
    if not revised and critic_agent.needs_revision(issues):
        crit = [i["message"] for i in issues if i["severity"] == "critical"]
        noun = "problem" if len(crit) == 1 else f"{len(crit)} problems"
        entry = await think(config, "critic", f"Found {'a ' if len(crit) == 1 else ''}{noun}: {'; '.join(crit[:3])}. "
                            "Sending it back for one revision.",
                            issues=len(issues), verdict="revise")
        return {"critic_feedback": issues, "reasoning_log": [entry]}
    for i in issues:  # looked again and still couldn't place it: say so on the plan, never plan around it silently
        if (i.get("fix") or {}).get("action") == "reresolve":
            plan.warnings.insert(0, f"{i['message']}. We couldn't confirm this place: check it, or type it with its state.")
    plan.review = critic_agent.verdict(state.get("critic_feedback") or issues if revised else issues, issues, revised)
    critic_agent.block(plan.review, critic_agent.guard(plan))
    if plan.review.status == "blocked":
        plan.warnings = [plan.review.summary + ".", *(w for w in plan.warnings if not w.startswith("You get home about "))]
    elif said := roads.not_by_road(plan):
        plan.warnings.append(said)
    plan.ideas = ideas.for_trip(plan, state["nights"], critic_agent.asked_for(plan.legs, state), state["origin_p"], state["stop_ps"], state["month"],
                                state.get("cannot"))
    entry = await think(config, "critic", plan.review.summary + ".", issues=len(plan.review.issues), verdict=plan.review.status)
    return {"plan": plan, "critic_feedback": issues if not revised else state.get("critic_feedback") or [],
            "reasoning_log": [entry]}


def after_critic(state: TripState) -> str:
    if state["plan"].review is None:
        return "revise"
    return "narrate" if llm.available() else END


async def revise(state: TripState, config: RunnableConfig) -> dict:
    upd, done = await brain_agent.revise(state, geocode)
    if stops := upd.get("stop_ps"):  # the first line of the progress log named the old places
        upd["cannot"] = await roads.cannot(upd["request"], state["origin_p"], stops, upd["nights"], state["month"])
        await _emit(config)("destination", "done", f"{state['origin_p'].label} → " + " → ".join(p.label for p in stops)
                            + f" · {sum(upd['nights'])} nights", "Choosing destination")
    entry = await think(config, "brain", ("Revising: " + "; ".join(done) + ".") if done else "Nothing I can change safely.")
    return {**upd, "reasoning_log": [entry]}


def after_revise(state: TripState) -> str:
    # Moved or reordered stops go back through research, which fetches only what's new.
    return "prepare" if (state.get("adjustments") or {}).get("refetch") else "synthesize"


async def narrate_node(state: TripState, config: RunnableConfig) -> dict:
    emit, plan = _emit(config), state["plan"]
    label = "Writing your trip summary"
    if plan.review and plan.review.status == "blocked":  # nothing to look forward to yet, so no summary that says so
        await emit("ai", "done", "No summary: this trip doesn't work yet", label)
        return {"plan": plan}
    await emit("ai", "running", label, label)
    try:
        plan.ai = await asyncio.wait_for(narrate(plan), NARRATE_TIMEOUT_S)
        critic_agent.guard(plan)  # the summary is checked like the day plan
        await emit("ai", "done", plan.ai.overview[:140] or "Summary ready", label)
    except Exception as e:  # the plan is still good without the AI layer
        log.warning("narrator failed: %s", e)
        await emit("ai", "warn", "AI summary unavailable right now — the plan below is complete", label)
    return {"plan": plan}


def build_plan_graph(checkpointer=None):
    g = StateGraph(TripState)
    g.add_node("brain", brain)
    g.add_node("prepare", prepare)
    g.add_node("run_step", run_step)
    g.add_node("gather", gather)
    g.add_node("scout", scout)
    g.add_node("transit", transit)
    g.add_node("stays", curator)
    g.add_node("synthesize", synthesize)
    g.add_node("critic", critic)
    g.add_node("revise", revise)
    g.add_node("narrate", narrate_node)
    g.add_edge(START, "brain")
    g.add_edge("brain", "prepare")
    g.add_conditional_edges("prepare", fan_out, ["run_step", "gather"])
    g.add_edge("run_step", "gather")
    for agent in ("scout", "transit", "stays"):
        g.add_edge("gather", agent)
    g.add_edge(["scout", "transit", "stays"], "synthesize")
    g.add_conditional_edges("synthesize", after_synthesize, ["run_step", "gather", "critic"])
    g.add_conditional_edges("critic", after_critic, ["revise", "narrate", END])
    g.add_conditional_edges("revise", after_revise, ["prepare", "synthesize"])
    g.add_edge("narrate", END)
    return g.compile(checkpointer=checkpointer)


_graphs: dict[bool, Any] = {}


def plan_graph(checkpointed: bool = False):
    """The compiled graph; the checkpointed one saves each plan's final state under its slug."""
    from .memory import checkpointer

    saver = checkpointer() if checkpointed else None
    key = saver is not None
    if key not in _graphs or (key and _graphs[key].checkpointer is not saver):
        _graphs[key] = build_plan_graph(saver)
    return _graphs[key]


async def run_plan(req: TripRequest, emit, *, prev_results: dict[str, Any] | None = None, parent: str | None = None,
                   day_overrides=None, think=None, thread_id: str | None = None) -> tuple[TripPlan, dict[str, Any]]:
    from .memory import checkpointer

    remember = bool(thread_id and checkpointer())
    configurable: dict[str, Any] = {"emit": emit, "think": think}
    if remember:
        configurable["thread_id"] = thread_id
    state = await plan_graph(checkpointed=remember).ainvoke(
        {"request": req, "prev_results": prev_results or {}, "parent": parent, "day_overrides": day_overrides or [], "results": {},
         "traveler_dna": req.traveler_dna or {}},
        config={"configurable": configurable, "recursion_limit": 100},
        **({"durability": "exit"} if remember else {}),  # one checkpoint per plan (its final state), not one per step
    )
    extras = dict(state["extras"])
    extras["results"] = dump_results(state.get("results") or {})  # PlanStore keeps this apart, for refine
    extras["reused_steps"] = len(state.get("reused") or [])
    return state["plan"], extras
