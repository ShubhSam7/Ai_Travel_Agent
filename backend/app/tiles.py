"""Ola Maps raster tiles for the web map, served through the backend.

The browser asks /api/map/tiles/{style}/{z}/{x}/{y}.png and never sees OLA_MAPS_API_KEY. Ola allows only
about 80 tiles a minute, so every tile is kept on disk (next to the HTTP cache) for 30 days and the
browser is told to keep it for a week; a tile is fetched from Ola once.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Response

from mcp_servers.common import http

from .config import get_settings

log = logging.getLogger("tiles")
router = APIRouter()

STYLES = {
    "default-light-standard", "default-dark-standard",  # plan page, light/dark
    "default-dark-standard-low-poi",                     # (earlier dark design)
    "default-light-standard-low-poi",                    # planner preview "Map": light, few shop icons
    "default-earth-standard",                            # planner preview "Terrain"
}
OLA_TILE = "https://api.olamaps.io/tiles/v1/styles/{style}/{z}/{x}/{y}.png"
DISK_TTL = 30 * 86_400
BROWSER_CACHE = "public, max-age=604800, immutable"
_client: httpx.AsyncClient | None = None


def tile_dir() -> Path:
    return Path(http.CACHE_PATH).parent / "tiles"


def _png(body: bytes) -> Response:
    return Response(body, media_type="image/png", headers={"Cache-Control": BROWSER_CACHE})


@router.get("/api/map/tiles/{style}/{z}/{x}/{y}.png")
async def tile(style: str, z: int, x: int, y: int) -> Response:
    if style not in STYLES or not 0 <= z <= 19 or not (0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(404, "No such tile")
    path = tile_dir() / style / str(z) / str(x) / f"{y}.png"
    if path.exists() and time.time() - path.stat().st_mtime < DISK_TTL:
        return _png(path.read_bytes())

    key = get_settings().ola_maps_api_key
    if not key:
        raise HTTPException(503, "Map tiles need OLA_MAPS_API_KEY")
    global _client
    _client = _client or httpx.AsyncClient(timeout=15)
    r = None
    for attempt in range(2):  # a map view asks for ~30 tiles at once; Ola sometimes drops one
        try:
            r = await _client.get(OLA_TILE.format(style=style, z=z, x=x, y=y), params={"api_key": key})
        except httpx.HTTPError as e:
            log.warning("Ola tile %s/%s/%s/%s failed: %s", style, z, x, y, type(e).__name__)
            r = None
        if r is not None and r.status_code < 500:
            break
        await asyncio.sleep(0.6)
    if r is None:
        raise HTTPException(502, "Map tile unavailable")
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
        log.warning("Ola tile %s/%s/%s/%s → %s", style, z, x, y, r.status_code)
        if path.exists():  # stale beats blank
            return _png(path.read_bytes())
        retry = {"Retry-After": r.headers.get("x-ratelimit-reset", "30").split(".")[0]} if r.status_code == 429 else {}
        raise HTTPException(503 if r.status_code == 429 else 502, "Map tile unavailable", headers=retry)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    return _png(r.content)
