"""The same outside world for every run: answers from maps, weather and search are kept the first time and replayed after,
so a changed score means the AI changed, not the weather.

Kept in data/ on this machine only (git-ignored): several map providers don't allow their data to be republished.
"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

FOREVER = 1e12
DAY = 86_400
AI_HOSTS = ("groq.com", "googleapis.com")


@contextmanager
def world(path: Path, tools: list[dict[str, Any]]):
    """Use `path` as the app's response cache. Answers the app would keep for a day or more never expire here; short-lived
    ones are mostly "it failed just now" and still do. `tools` collects each lookup: recorded, or live with its time."""
    from mcp_servers.common import http

    class World(http.Cache):
        def get(self, key: str) -> Any | None:
            hit = super().get(key)
            if hit is not None:
                tools.append({"tool": _tool(key), "recorded": True})
            return hit

        def set(self, key: str, value: Any, ttl: float) -> None:
            with self._lock:
                self.db.execute("REPLACE INTO http VALUES (?,?,?)", (key, json.dumps(value), FOREVER if ttl >= DAY else time.time() + ttl))
                self.db.commit()

    async def send(self, request, **kw):
        start, host = time.perf_counter(), request.url.host
        status: int | str = "failed"
        try:
            r = await real(self, request, **kw)
            status = r.status_code
            return r
        finally:
            if not host.endswith(AI_HOSTS):  # only the host: some APIs take their key in the address
                tools.append({"tool": host, "recorded": False, "status": status, "ms": round((time.perf_counter() - start) * 1000)})

    before, real = http._cache, httpx.AsyncClient.send
    http._cache, httpx.AsyncClient.send = World(path), send
    try:
        yield
    finally:
        http._cache, httpx.AsyncClient.send = before, real


def _tool(key: str) -> str:
    return key.split(":", 1)[0] if ":" in key[:24] else "http"
