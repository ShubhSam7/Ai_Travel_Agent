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
        self._subs: dict[str, list[asyncio.Queue]] = {}

    def create(self, request: dict[str, Any]) -> str:
        while True:
            slug = "".join(secrets.choice(ALPHABET) for _ in range(6))
            try:
                self.db.execute("INSERT INTO plans (slug, status, request, created) VALUES (?,?,?,?)",
                                (slug, "running", json.dumps(request, default=str), time.time()))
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
        }

    async def add_event(self, slug: str, event: dict[str, Any]) -> None:
        events = json.loads(self.db.execute("SELECT events FROM plans WHERE slug=?", (slug,)).fetchone()[0] or "[]")
        event = {**event, "i": len(events), "t": round(time.time(), 2)}  # i = sequence number for SSE de-dup
        events.append(event)
        self.db.execute("UPDATE plans SET events=? WHERE slug=?", (json.dumps(events), slug))
        self.db.commit()
        await self._publish(slug, {"type": "progress", **event})

    async def finish(self, slug: str, plan: dict | None, extras: dict | None, error: str | None = None) -> None:
        status = "failed" if error else "done"
        self.db.execute("UPDATE plans SET status=?, plan=?, extras=?, error=? WHERE slug=?",
                        (status, json.dumps(plan, default=str) if plan else None,
                         json.dumps(extras, default=str) if extras else None, error, slug))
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
