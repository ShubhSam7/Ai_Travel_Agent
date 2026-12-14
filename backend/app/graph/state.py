"""Shared state of the planning graph."""

from __future__ import annotations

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
    # research: tool results by cache key (parallel steps merge into it)
    results: Annotated[dict[str, Any], merge]
    reused: list[str]
    # output
    plan: TripPlan
    extras: dict[str, Any]
    ai: AiNotes | None
