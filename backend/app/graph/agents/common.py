"""Shared bits of the planning agents: reasoning-log entries and LLM calls that never sink a plan."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, TypeVar

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from backend.app import llm

log = logging.getLogger("travel.agents")
M = TypeVar("M", bound=BaseModel)
AGENTS = ("brain", "scout", "transit", "stays", "critic")
JUDGE_TIMEOUT_S = 12  # past this the agent keeps its deterministic result: a slow model must not stall the plan


async def think(config: RunnableConfig, agent: str, thought: str, **extra: Any) -> dict[str, Any]:
    """One reasoning-log entry. Also handed to `configurable["think"]` when the caller streams thoughts live."""
    entry = {"agent": agent, "thought": thought[:400], "t": round(time.time(), 3), **extra}
    if cb := (config.get("configurable") or {}).get("think"):
        try:
            await cb(entry)
        except Exception as e:  # noqa: BLE001 — a lost thought must not stop the plan
            log.warning("think callback failed: %s", e)
    return entry


async def judge(agent: str, system: str, user: str, model: type[M], max_tokens: int = 900) -> M | None:
    """One JSON judgement (the subagents run at once, on the "fast" role), or None when AI is off or the call fails (the agent then keeps
    its deterministic result)."""
    if not llm.available():
        return None
    try:
        return await asyncio.wait_for(llm.complete_json("reasoner" if agent == "brain" else "fast", [{"role": "system", "content": system},
                                                                     {"role": "user", "content": user[:6000]}],
                                                        model, temperature=0.2, max_tokens=max_tokens), JUDGE_TIMEOUT_S)
    except TimeoutError:
        log.warning("%s judgement timed out after %ss", agent, JUDGE_TIMEOUT_S)
        return None
    except Exception as e:  # noqa: BLE001
        log.warning("%s judgement failed: %s", agent, e)
        return None


def short(label: str) -> str:
    return label.split(",")[0].strip()


def strip_lead(text: str, *names: str) -> str:
    """'Old Quarter – ₹700/night, central' → 'central' style clean-up: models like to repeat the name first."""
    t = (text or "").strip()
    for n in names:
        if n and t.lower().startswith(n.lower()):
            t = t[len(n):].lstrip(" :–—-,")
    return t[:1].upper() + t[1:] if t else t
