"""Shared state of the planning graph.

Every value is a plain dict / list / scalar or a Pydantic model, so the state checkpoints cleanly
(LangGraph's msgpack serializer). Never put callables (research Steps) or open handles here."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from backend.app.models import AiNotes, DayOverride, StopRequest, TripPlan, TripRequest
from mcp_servers.common.geocode import Place


def merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    return {**(a or {}), **(b or {})}


class TripState(TypedDict, total=False):
    # input
    request: TripRequest
    prev_results: dict[str, Any]          # tool results of the plan this one is refined from (by cache key)
    parent: str | None
    day_overrides: list[DayOverride]
    # destination
    month: int
    stop_reqs: list[StopRequest]
    nights: list[int]
    origin_p: Place
    stop_ps: list[Place]
    suggestion: str | None
    cannot: dict[str, Any] | None          # why the way they asked to travel can't work (see roads.py); None = it can
    # research: tool results by cache key (parallel steps merge into it)
    results: Annotated[dict[str, Any], merge]
    reused: list[str]
    leg_dates: list[Any]                   # the day each leg really leaves, when that differs from the planned nights
    date_rounds: int                       # how often legs were searched again for such a day
    # agents (commit 2 fills these)
    traveler_dna: dict[str, Any]           # cross-trip preferences sent by the browser
    intent_brief: dict[str, Any]           # Brain: vibe, must-haves, dealbreakers, pace, budget ceiling
    missions: dict[str, str]               # Brain → each subagent ("scout" / "transit" / "stays")
    scout_report: dict[str, Any]           # season warnings, closures, ranked activities, swaps
    transit_report: dict[str, Any]         # per-leg fatigue, trade-off notes, recommended option
    stays_report: dict[str, Any]           # 3-5 curated stays per stop with reasons; junk dropped
    critic_feedback: list[dict[str, Any]]  # Reality Critic issues: {kind, severity, message, target, fix}
    revision_count: int                    # hard cap: 1
    adjustments: dict[str, Any]            # the critic's fixes for synthesize: cheapest_legs, fit_dates, rest_after_long_transit, avoid_stays, refetch
    reasoning_log: Annotated[list[dict[str, Any]], operator.add]  # {agent, thought, action, t}, appended by any node
    # output
    plan: TripPlan
    extras: dict[str, Any]
    ai: AiNotes | None
