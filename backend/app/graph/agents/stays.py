"""Stays & Local Curator: throws out map results that aren't places a traveller can book (college hostels,
hospitals, PGs, offices), then shortlists 3-5 per stop with a one-line reason.

The junk filter is deterministic and also runs when AI is off; the composer applies it to every stay list."""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from backend.app import money, prompts, season_text
from backend.app.models import Stay

from .common import judge, short, strip_lead, think
from .research import by_key

JUNK = re.compile(
    r"\b(college|university|institute|iit|nit|school|vidyalaya|hospital|clinic|medical|office|bank|atm|police|"
    r"paying guest|p\.?g\.?|boys|girls|ladies|gents|staff|quarters|pwd|circuit house|cantonment|army|barracks|"
    r"hostel block|hall of residence|residential complex|apartments? society)\b", re.IGNORECASE)


def is_junk(name: str | None) -> bool:
    return not name or not re.search(r"[A-Za-z]", name) or bool(JUNK.search(name))


def clean_stays(found: list[Stay]) -> tuple[list[Stay], list[str]]:
    """Bookable stays in their original order, and the names dropped (junk or duplicate)."""
    kept: list[Stay] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for s in found:
        k = re.sub(r"\W+", " ", s.name or "").strip().lower()
        if is_junk(s.name) or k in seen:
            dropped.append(s.name or "(unnamed)")
            continue
        seen.add(k)
        kept.append(s)
    return kept, dropped


class Pick(BaseModel):
    name: str
    why: str = ""


class StaysJudgement(BaseModel):
    stops: dict[str, list[Pick]] = Field(default_factory=dict)
    thought: str = ""


def curate(found: list[Stay], picks: list[dict[str, str]], avoid: list[str] | None = None) -> list[Stay]:
    """The composer's view: junk out, the curator's picks first with their reason, then the rest."""
    kept, _ = clean_stays(found)
    avoid_l = {a.lower() for a in avoid or []}
    kept = [s for s in kept if s.name.lower() not in avoid_l]
    why = {p["name"].lower(): p.get("why") or None for p in picks}
    first = [s.model_copy(update={"note": why[s.name.lower()]}) for s in kept if s.name.lower() in why]
    first.sort(key=lambda s: list(why).index(s.name.lower()))
    return first + [s for s in kept if s.name.lower() not in why]


async def curator(state: dict[str, Any], config: RunnableConfig) -> dict[str, Any]:
    res = by_key(state)
    prev = (state.get("stays_report") or {}).get("stops", {})
    stops: dict[str, dict[str, Any]] = {}
    ask: dict[str, list[dict[str, Any]]] = {}
    for i, p in enumerate(state["stop_ps"]):
        kept, dropped = clean_stays(res.get(f"stays{i}") or [])
        names = [s.name for s in kept]
        if p.label in prev and prev[p.label]["kept"] == names:
            stops[p.label] = prev[p.label]
            continue
        stops[p.label] = {"kept": names, "dropped": dropped, "picks": []}
        if len(kept) > 3:
            ask[p.label] = [{"name": s.name, "kind": s.kind.value,
                             "per_night": s.price_per_night.mid if s.price_per_night else None} for s in kept[:15]]
    if not ask and prev and all(k in prev for k in stops):
        return {}
    brief, j = state.get("intent_brief") or {}, None
    if ask:
        res_tips = {p.label: [x.text[:140] for x in (res.get(f"social{i}") or {}).get("reddit", [])][:3]
                    for i, p in enumerate(state["stop_ps"])}
        j = await judge("stays", prompts.STAYS, json.dumps({
            "vibe": brief.get("vibe"), "budget": brief.get("budget_note"), "travelers": state["request"].travelers,
            "mission": (state.get("missions") or {}).get("stays"),
            "stops": {k: {"stays": v, "local_tips": res_tips.get(k, [])} for k, v in ask.items()}}, ensure_ascii=False),
            StaysJudgement)
    by_short, budget = {short(k).lower(): k for k in ask}, state["request"].budget_inr
    for stop, picks in (j.stops if j else {}).items():
        full = by_short.get(short(stop).lower())
        if not full:
            continue
        real = {n.lower(): n for n in stops[full]["kept"]}
        ok = lambda s, at=[season_text.spot(full, state["month"])]: not season_text.unsafe(s, at)  # noqa: E731, B006
        stops[full]["picks"] = [{"name": real[p.name.lower()], "why": money.keep_sentences(
            money.not_yet(strip_lead(p.why, real[p.name.lower()])[:140], budget), ok)}
                                for p in picks if p.name.lower() in real][:5]
    junk = sum(len(v["dropped"]) for v in stops.values())
    said = money.not_yet(j.thought, budget) if j else ""
    thought = (said if said else
               f"Shortlisted stays for {len(stops)} stop(s)" + (f", dropped {junk} that aren't real stays (hostels of "
                                                                 "colleges, hospitals, offices or duplicates)" if junk else "") + ".")
    entry = await think(config, "stays", thought, dropped=junk)
    return {"stays_report": {"stops": stops}, "reasoning_log": [entry]}
