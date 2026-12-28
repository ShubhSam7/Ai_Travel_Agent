"""Discovery & Vibe Scout: season verdicts, what's left out this month, the sights that fit the vibe, offbeat swaps.

Deterministic first (closures come from seasons.yaml via the research step), then one LLM pass that ranks
activities for the vibe and writes warnings. Every name the model returns must exist in the data."""

from __future__ import annotations

import calendar
import json
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from backend.app import money, prompts, season_text

from .common import judge, short, think
from .research import by_key


class ScoutJudgement(BaseModel):
    warnings: list[str] = Field(default_factory=list)
    rank: dict[str, list[str]] = Field(default_factory=dict)
    swaps: list[str] = Field(default_factory=list)
    thought: str = ""


def stop_facts(state: dict[str, Any]) -> list[dict[str, Any]]:
    res = by_key(state)
    out = []
    for i, p in enumerate(state["stop_ps"]):
        season = res.get(f"season{i}")
        acts = res.get(f"acts{i}") or []
        social = res.get(f"social{i}") or {}
        out.append({
            "stop": p.label,
            "season": {"label": season.label, "score": season.score, "why": season.reasons[:2]} if season else None,
            "open": [f"{a.name} ({a.category})" for a in acts if a.season_ok][:18],
            "left_out": sum(not a.season_ok for a in acts),  # a count only: the model never sees their names
            "tips": [x.text[:160] for k in ("reddit", "instagram", "x") for x in social.get(k, [])][:4],
        })
    return out


def _known(facts: list[dict[str, Any]]) -> tuple[set[str], dict[str, set[str]]]:
    names: set[str] = set()
    acts: dict[str, set[str]] = {}
    for f in facts:
        names.add(short(f["stop"]).lower())
        a = {x.rsplit(" (", 1)[0].lower() for x in f["open"]}
        acts[f["stop"]] = a
        names |= a
    return names, acts


def ground(j: ScoutJudgement, facts: list[dict[str, Any]]) -> ScoutJudgement:
    """Keep only warnings and swaps that name a stop or place from the data, and ranks of real activities."""
    names, acts = _known(facts)
    mentions = lambda s: any(n and n in s.lower() for n in names)  # noqa: E731
    by_short = {short(f["stop"]).lower(): f["stop"] for f in facts}
    rank: dict[str, list[str]] = {}
    for stop, items in j.rank.items():
        full = by_short.get(short(stop).lower())
        if full:
            rank[full] = [x for x in items if isinstance(x, str) and x.lower() in acts[full]][:6]
    return ScoutJudgement(warnings=[w for w in j.warnings if mentions(w)][:3], rank=rank,
                          swaps=[s for s in j.swaps if mentions(s)][:2], thought=j.thought)


def _summary(facts: list[dict[str, Any]], month: int) -> str:
    bits = []
    for f in facts:
        s = f["season"]
        part = f"{short(f['stop'])}: {s['label'].lower()} in {calendar.month_abbr[month]}" if s else short(f["stop"])
        if f["left_out"]:
            part += f", {f['left_out']} left out as closed or unsafe"
        bits.append(part)
    return "Season check — " + "; ".join(bits) + "."


async def scout(state: dict[str, Any], config: RunnableConfig) -> dict[str, Any]:
    facts = stop_facts(state)
    key = sorted(f["stop"] for f in facts)  # a reorder is not a reason to judge the same stops again
    prev = state.get("scout_report") or {}
    if prev.get("key") == key:  # the revision pass: same stops, nothing new to judge
        return {}
    brief = state.get("intent_brief") or {}
    j = await judge("scout", prompts.SCOUT, json.dumps({
        "vibe": brief.get("vibe"), "dealbreakers": brief.get("dealbreakers"), "mission": (state.get("missions") or {}).get("scout"),
        "month": calendar.month_name[state["month"]], "stops": facts}, ensure_ascii=False), ScoutJudgement)
    j, budget = ground(j, facts) if j else ScoutJudgement(), state["request"].budget_inr
    spots, open_ = [season_text.spot(p.label, state["month"]) for p in state["stop_ps"]], [x.rsplit(" (", 1)[0] for f in facts for x in f["open"]]
    fine = lambda s: not season_text.unsafe(s, spots, open_)  # noqa: E731
    j.warnings = [w for w in j.warnings if fine(w) and not money.says_it_fits(w, budget)]
    j.swaps = [s for s in j.swaps if fine(s)]
    j.thought = money.keep_sentences(j.thought, fine)
    report = {"key": key, "stops": facts, "warnings": j.warnings, "rank": j.rank, "swaps": j.swaps}
    entry = await think(config, "scout", money.not_yet(j.thought, budget) or _summary(facts, state["month"]),
                        warnings=len(j.warnings), swaps=j.swaps[:2])
    return {"scout_report": report, "reasoning_log": [entry]}
