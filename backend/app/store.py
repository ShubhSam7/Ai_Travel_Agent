"""Plan storage (SQLite) + live event fan-out for SSE subscribers."""

from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes (l/1, o/0, i)


class PlanStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS plans (
            slug TEXT PRIMARY KEY, status TEXT, request TEXT, plan TEXT, extras TEXT,
            events TEXT DEFAULT '[]', error TEXT, created REAL)""")
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(plans)")}
        for col in ("results", "parent"):  # added with the LLM layer; older databases get them here
            if col not in cols:
                self.db.execute(f"ALTER TABLE plans ADD COLUMN {col} TEXT")
        self.db.execute("""CREATE TABLE IF NOT EXISTS chats (
            slug TEXT, i INTEGER, role TEXT, content TEXT, meta TEXT, created REAL, PRIMARY KEY (slug, i))""")
        self.db.commit()
        self._subs: dict[str, list[asyncio.Queue]] = {}

    def create(self, request: dict[str, Any], parent: str | None = None) -> str:
        while True:
            slug = "".join(secrets.choice(ALPHABET) for _ in range(6))
            try:
                self.db.execute("INSERT INTO plans (slug, status, request, created, parent) VALUES (?,?,?,?,?)",
                                (slug, "running", json.dumps(request, default=str), time.time(), parent))
                self.db.commit()
                return slug
            except sqlite3.IntegrityError:
                continue

    def get(self, slug: str) -> dict[str, Any] | None:
        r = self.db.execute("SELECT * FROM plans WHERE slug=?", (slug,)).fetchone()
        if not r:
            return None
        return {
            "slug": r["slug"], "status": r["status"], "error": r["error"],
            "request": json.loads(r["request"]),
            "plan": json.loads(r["plan"]) if r["plan"] else None,
            "extras": json.loads(r["extras"]) if r["extras"] else None,
            "events": json.loads(r["events"] or "[]"),
            "parent": r["parent"],
        }

    def results(self, slug: str) -> str | None:
        """Raw tool results of a finished plan (JSON), for a refined plan to reuse."""
        r = self.db.execute("SELECT results FROM plans WHERE slug=?", (slug,)).fetchone()
        return r[0] if r else None

    # ---- chat history (per plan, so a shared link shows the conversation)

    def chat(self, slug: str) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT role, content, meta FROM chats WHERE slug=? ORDER BY i", (slug,)).fetchall()
        return [{"role": r["role"], "content": r["content"], **(json.loads(r["meta"]) if r["meta"] else {})} for r in rows]

    def add_chat(self, slug: str, role: str, content: str, meta: dict[str, Any] | None = None) -> None:
        n = self.db.execute("SELECT COUNT(*) FROM chats WHERE slug=?", (slug,)).fetchone()[0]
        self.db.execute("INSERT INTO chats (slug, i, role, content, meta, created) VALUES (?,?,?,?,?,?)",
                        (slug, n, role, content, json.dumps(meta, default=str) if meta else None, time.time()))
        self.db.commit()

    def copy_chat(self, src: str, dst: str) -> None:
        """A chat edit makes a new version: its conversation carries on there."""
        for m in self.chat(src):
            role, content = m.pop("role"), m.pop("content")
            self.add_chat(dst, role, content, m or None)

    async def add_event(self, slug: str, event: dict[str, Any]) -> None:
        events = json.loads(self.db.execute("SELECT events FROM plans WHERE slug=?", (slug,)).fetchone()[0] or "[]")
        event = {**event, "i": len(events), "t": round(time.time(), 2)}  # i = sequence number for SSE de-dup
        events.append(event)
        self.db.execute("UPDATE plans SET events=? WHERE slug=?", (json.dumps(events), slug))
        self.db.commit()
        # "type" routes the queue message; the event's own type (agent_thought / critic_check) rides as "kind".
        await self._publish(slug, {**event, "type": "progress", "kind": event.get("type", "progress")})

    async def finish(self, slug: str, plan: dict | None, extras: dict | None, error: str | None = None) -> None:
        status = "failed" if error else "done"
        extras = dict(extras) if extras else None
        results = extras.pop("results", None) if extras else None  # big; kept apart from what the UI loads
        self.db.execute("UPDATE plans SET status=?, plan=?, extras=?, error=?, results=? WHERE slug=?",
                        (status, json.dumps(plan, default=str) if plan else None,
                         json.dumps(extras, default=str) if extras else None, error, results, slug))
        self.db.commit()
        await self._publish(slug, {"type": status, "error": error})

    def subscribe(self, slug: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs.setdefault(slug, []).append(q)
        return q

    def unsubscribe(self, slug: str, q: asyncio.Queue) -> None:
        if q in self._subs.get(slug, []):
            self._subs[slug].remove(q)

    async def _publish(self, slug: str, msg: dict[str, Any]) -> None:
        for q in list(self._subs.get(slug, [])):
            await q.put(msg)
