"""Polite HTTP for free public APIs: identifying User-Agent, SQLite response cache,
per-host throttling, retries with exponential backoff, and mirror fallback.

Free endpoints (Nominatim, Overpass, OSRM demo) ask automated clients to cache and go slow —
this module is how we stay a good citizen and keep the app fast.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

USER_AGENT = "ai-travel-agent/0.1 (personal learning project)"


class _RedactKeys(logging.Filter):
    """httpx logs every request URL at INFO; some APIs (Ola Maps, Geoapify) take their key in the URL."""

    PATTERN = re.compile(r"((?:api_?key|apiKey|key)=)[^&\s\"']+", re.I)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.PATTERN.sub(r"\1<redacted>", record.getMessage())
        record.args = ()
        return True


logging.getLogger("httpx").addFilter(_RedactKeys())
CACHE_PATH = Path(os.getenv("CACHE_PATH", Path(__file__).resolve().parents[2] / "data" / "cache.db"))
DAY = 86_400

# Minimum seconds between requests to the same host (public-instance usage policies).
MIN_INTERVAL = {"nominatim.openstreetmap.org": 1.0, "overpass-api.de": 1.0, "router.project-osrm.org": 0.5,
                "commons.wikimedia.org": 0.2, "en.wikipedia.org": 0.2, "en.wikivoyage.org": 0.2}
_last_call: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}


class PermanentError(RuntimeError):
    """4xx from an API (bad key, out of credits, not found): fail fast instead of retrying."""

    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body}")
        self.status = status


class Cache:
    """SQLite response cache. One connection shared by the event loop and worker threads (Reddit research
    runs in asyncio.to_thread), so every use holds a lock: sqlite3 connections must not be used by two
    threads at the same moment ("bad parameter or other API misuse")."""

    def __init__(self, path: Path = CACHE_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self.db.execute("CREATE TABLE IF NOT EXISTS http (key TEXT PRIMARY KEY, value TEXT, expires REAL)")

    def get(self, key: str) -> Any | None:
        with self._lock:
            row = self.db.execute("SELECT value, expires FROM http WHERE key=?", (key,)).fetchone()
        if row and row[1] > time.time():
            return json.loads(row[0])
        return None

    def set(self, key: str, value: Any, ttl: float) -> None:
        with self._lock:
            self.db.execute("REPLACE INTO http VALUES (?,?,?)", (key, json.dumps(value), time.time() + ttl))
            self.db.commit()


_cache: Cache | None = None


def cache() -> Cache:
    global _cache
    if _cache is None:
        _cache = Cache()
    return _cache


def _key(method: str, url: str, params: Any, data: Any) -> str:
    raw = json.dumps([method, url, params, data], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


async def _throttle(host: str) -> None:
    gap = MIN_INTERVAL.get(host, 0)
    if not gap:
        return
    lock = _locks.setdefault(host, asyncio.Lock())
    async with lock:
        wait = _last_call.get(host, 0) + gap - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call[host] = time.monotonic()


def _agent_for(host: str) -> dict[str, str]:
    """Wikimedia asks for "client/version (contact)"; nobody else is sent the contact."""
    if not re.search(r"(^|\.)(wikipedia|wikivoyage|wikimedia|wikidata)\.org$", host):
        return {}
    from backend.app.config import get_settings

    contact = get_settings().wikimedia_contact
    return {"User-Agent": f"TripPlannerBot/1.0 ({contact}) httpx/{httpx.__version__}"} if contact else {}


async def fetch_json(
    url: str | list[str],
    *,
    method: str = "GET",
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    ttl: float = DAY,
    retries: int = 3,
    timeout: float = 30.0,
    client: httpx.AsyncClient | None = None,
) -> Any:
    """GET/POST returning parsed JSON. `url` may be a list of mirrors tried in order.
    Results are cached for `ttl` seconds (0 disables caching). `headers` (e.g. API keys) are
    deliberately NOT part of the cache key, so secrets never land in data/cache.db."""
    urls = [url] if isinstance(url, str) else url
    key = _key(method, "|".join(sorted(urls)), params, data)  # mirror order must not change the cache key
    if ttl and (hit := cache().get(key)) is not None:
        return hit

    owns = client is None
    client = client or httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=timeout)
    last_err: Exception | None = None
    try:
        for attempt in range(retries):
            for u in urls:
                host = urlparse(u).hostname or ""
                await _throttle(host)
                try:
                    r = await client.request(method, u, params=params, data=data,
                                             headers={**_agent_for(host), **(headers or {})} or None)
                    if r.status_code in (400, 401, 402, 403, 404):  # caller errors: retrying won't help
                        raise PermanentError(r.status_code, r.text[:200])
                    if r.status_code in (429, 502, 503, 504):
                        raise httpx.HTTPStatusError(f"busy {r.status_code}", request=r.request, response=r)
                    r.raise_for_status()
                    value = r.json()
                    if ttl:
                        cache().set(key, value, ttl)
                    return value
                except PermanentError:
                    raise
                except (httpx.HTTPError, ValueError) as e:
                    last_err = e
            await asyncio.sleep(2**attempt)
    finally:
        if owns:
            await client.aclose()
    raise RuntimeError(f"All attempts failed for {urls[0]}: {last_err}")
