"""The planning graph's memory: one SQLite checkpointer for the whole app, keyed by plan slug (thread_id).

Opened once in the FastAPI lifespan, on the Railway volume next to app.db, with WAL and a busy timeout so the
API's other SQLite users never see "database is locked". Runs persist only their final state
(`durability="exit"`): one checkpoint per plan, holding the intent brief, the subagents' reports, the critic's
findings and the reasoning log, which the chat reads back as context.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

log = logging.getLogger("travel.memory")

_saver: AsyncSqliteSaver | None = None
_conn: aiosqlite.Connection | None = None
BUSY_TIMEOUT_MS = 5000


async def open_checkpointer(path: Path) -> AsyncSqliteSaver:
    global _saver, _conn
    if _saver is not None:
        return _saver
    path.parent.mkdir(parents=True, exist_ok=True)
    _conn = await aiosqlite.connect(str(path))
    await _conn.execute("PRAGMA journal_mode=WAL")
    await _conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    await _conn.execute("PRAGMA synchronous=NORMAL")
    _saver = AsyncSqliteSaver(_conn)
    await _saver.setup()
    log.info("agent checkpoints at %s", path)
    return _saver


async def close_checkpointer() -> None:
    global _saver, _conn
    if _conn is not None:
        await _conn.close()
    _saver, _conn = None, None


def checkpointer() -> AsyncSqliteSaver | None:
    return _saver


async def recall(slug: str) -> dict[str, Any] | None:
    """The final graph state saved for a plan, or None (plans made before checkpoints, or memory off)."""
    if _saver is None:
        return None
    from .graph import plan_graph  # the graph module imports nothing from here at import time

    try:
        snap = await plan_graph(checkpointed=True).aget_state({"configurable": {"thread_id": slug}})
    except Exception as e:  # noqa: BLE001 — memory is a bonus, never a reason to fail a chat
        log.warning("recall %s failed: %s", slug, e)
        return None
    return snap.values or None


def agent_notes(state: dict[str, Any] | None) -> str:
    """A compact digest of what the agents concluded, for the chat's system prompt."""
    if not state:
        return ""
    out: list[str] = []
    brief = state.get("intent_brief") or {}
    if brief.get("vibe"):
        out.append(f"Traveller's vibe: {brief['vibe']}")
    if brief.get("dealbreakers"):
        out.append(f"Avoid: {', '.join(brief['dealbreakers'][:5])}")
    scout = state.get("scout_report") or {}
    out += [f"Scout warning: {w}" for w in scout.get("warnings", [])[:3]]
    out += [f"Scout idea: {s}" for s in scout.get("swaps", [])[:2]]
    for leg in (state.get("transit_report") or {}).get("legs", [])[:6]:
        if leg.get("options"):
            o = leg["options"][leg.get("choose", 0)]
            note = (leg.get("notes") or [""] * (leg.get("choose", 0) + 1))[leg.get("choose", 0)] if leg.get("notes") else ""
            out.append(f"Transit {leg['from']}→{leg['to']}: {o['label']} ({o['hours']}h)" + (f", {note}" if note else ""))
    for stop, rep in ((state.get("stays_report") or {}).get("stops") or {}).items():
        picks = ", ".join(f"{p['name']} ({p['why']})" if p.get("why") else p["name"] for p in rep.get("picks", [])[:3])
        if picks:
            out.append(f"Stays picked near {stop.split(',')[0]}: {picks}")
    for i in (state.get("critic_feedback") or [])[:4]:
        out.append(f"Critic ({i['severity']}): {i['message']}")
    return "\n".join(out)[:2500]
