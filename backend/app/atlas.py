"""What the 3D atlas draws for a plan: every place the chosen routes pass through, with coordinates, and the real
line of each road stretch. Plans store names ("Sirhind Jn (SIR)", "Bhopal Airport"), not coordinates, so these are
worked out from the station list, the airport list and the plan's own stops."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from mcp_servers.common.flights import airports
from mcp_servers.common.geocode import haversine_km
from mcp_servers.common.http import cache, fetch_json
from mcp_servers.geo.logic import OSRM_URL
from mcp_servers.rail import server as rail

from .models import Leg, Mode, TripPlan

log = logging.getLogger("travel.atlas")
Point = tuple[float, float]  # lon, lat
ROAD_TTL = 60 * 86_400
ROADS_TIMEOUT_S = 14


def place_name(label: str) -> str:
    """ "Sirhind Jn (SIR)" → "Sirhind", "Bhopal Airport" → "Bhopal", "Konkan (Ratnagiri), Maharashtra" → "Konkan (Ratnagiri)"."""
    s = re.sub(r" \([A-Z]{2,5}\)$", "", label.split(",")[0].strip())
    return re.sub(r" (Jn\.?|Junction|Airport|Cantt\.?)$", "", s).strip()


def _by_code(label: str, mode: Mode) -> Point | None:
    m = re.search(r"\(([A-Z]{2,5})\)$", label.strip())
    if not m:
        return None
    if mode is Mode.flight:
        return next(((a.lon, a.lat) for a in airports() if a.code == m.group(1)), None)
    st = rail.src().get(m.group(1))
    return (st.lon, st.lat) if st and st.lat is not None else None


def _airport_named(label: str) -> Point | None:
    if not label.endswith(" Airport"):
        return None
    return next(((a.lon, a.lat) for a in airports() if a.name == label.removesuffix(" Airport")), None)


def ends(legs: list[Leg], start: Point | None, finish: Point | None) -> list[tuple[Point | None, Point | None]]:
    """Coordinates of both ends of each leg. An end without a code takes its neighbour's: the bus leaves from the
    station where the train came in."""
    out: list[list[Point | None]] = [[_by_code(x.from_place, x.mode) or _airport_named(x.from_place),
                                      _by_code(x.to_place, x.mode) or _airport_named(x.to_place)] for x in legs]
    if out:
        out[0][0] = out[0][0] if legs[0].mode in (Mode.train, Mode.flight) and out[0][0] else start
        out[-1][1] = out[-1][1] if legs[-1].mode in (Mode.train, Mode.flight) and out[-1][1] else finish
    for i in range(len(out) - 1):
        out[i][1] = out[i][1] or out[i + 1][0]
        out[i + 1][0] = out[i + 1][0] or out[i][1]
    return [(a, b) for a, b in out]


def simplify(line: list[Point], near: list[Point], fine: float = 0.0003, coarse: float = 0.002) -> list[Point]:
    """Douglas–Peucker, keeping mountain bends within ~25 km of a stop and only the shape of long highways."""
    def tolerance(p: Point) -> float:
        return fine if any(abs(p[0] - q[0]) < 0.25 and abs(p[1] - q[1]) < 0.25 for q in near) else coarse

    if len(line) < 3:
        return line
    keep, stack = {0, len(line) - 1}, [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = line[a], line[b]
        dx, dy = x2 - x1, y2 - y1
        n = (dx * dx + dy * dy) ** 0.5
        best, at = 0.0, -1
        for i in range(a + 1, b):
            x, y = line[i]
            d = abs(dy * (x - x1) - dx * (y - y1)) / n if n else ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
            d /= tolerance(line[i])
            if d > best:
                best, at = d, i
        if best > 1:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [(round(line[i][0], 4), round(line[i][1], 4)) for i in sorted(keep)]


async def road_line(a: Point, b: Point, near: list[Point], through: list[Point] | None = None) -> dict[str, Any] | None:
    """{km, path} of the drive (sent `through` towns when the short road is shut), or None when the router can't answer (the atlas then draws a straight hop)."""
    key = f"roadline2:{a[0]:.3f},{a[1]:.3f}:{b[0]:.3f},{b[1]:.3f}" + "".join(f":{x:.3f},{y:.3f}" for x, y in through or [])
    if (hit := cache().get(key)) is not None:
        return hit
    try:
        data = await fetch_json(OSRM_URL.split("{")[0] + ";".join(f"{x},{y}" for x, y in (a, *(through or []), b)),
                                params={"overview": "full", "geometries": "geojson"}, ttl=0, retries=1, timeout=10)
        r = data["routes"][0]
        line = [(float(x), float(y)) for x, y in r["geometry"]["coordinates"]]
    except Exception as e:  # noqa: BLE001 — a missing line is drawn as a straight hop
        log.info("no road line %s → %s: %s", a, b, e)
        return None
    out = {"km": round(r["distance"] / 1000, 1), "path": simplify(line, near)}
    cache().set(key, out, ROAD_TTL)
    return out


async def atlas(plan: TripPlan, origin: dict[str, Any] | None) -> dict[str, Any]:
    """{"segments": [{leg, i, mode, from, to, a, b, km, path}]} for the options the plan uses, in travel order."""
    home = (origin["lon"], origin["lat"]) if origin else None
    stops = [(s.lon, s.lat) for s in plan.stops]
    chain = [home, *stops, home]
    segs: list[dict[str, Any]] = []
    drives: dict[int, list[Point]] = {}  # segment → towns its road is sent through
    for li, leg in enumerate(plan.legs):
        opt = leg.pick
        a, b = (chain[li], chain[li + 1]) if li + 1 < len(chain) else (None, None)
        if not opt:
            segs.append({"leg": li, "i": 0, "mode": None, "from": place_name(leg.from_name), "to": place_name(leg.to_name), "a": a, "b": b})
            continue
        for i, (x, (p, q)) in enumerate(zip(opt.legs, ends(opt.legs, a, b))):
            segs.append({"leg": li, "i": i, "mode": x.mode.value, "from": place_name(x.from_place), "to": place_name(x.to_place), "a": p, "b": q})
            if x.through:
                drives[len(segs) - 1] = x.through

    async def line(s: dict[str, Any], through: list[Point] | None) -> None:
        if s["mode"] in ("bus", "cab") and s["a"] and s["b"] and haversine_km(s["a"][1], s["a"][0], s["b"][1], s["b"][0]) > 0.5:
            if got := await road_line(s["a"], s["b"], stops, through):
                s.update(got)

    tasks = [asyncio.create_task(line(s, drives.get(i))) for i, s in enumerate(segs)]
    if tasks:
        _, late = await asyncio.wait(tasks, timeout=ROADS_TIMEOUT_S)
        for t in late:
            t.cancel()
    return {"origin": home, "segments": segs, "complete": all(s.get("path") for s in segs if s["mode"] in ("bus", "cab") and s["a"] != s["b"])}
