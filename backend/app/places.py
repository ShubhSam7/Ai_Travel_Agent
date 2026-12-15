"""Place resolution for trips: the geocoder (mcp_servers/common/geocode.py) plus an LLM clean-up step.

The LLM turns typos and bare village names into "Place, District, State" using the trip's other stops as
context ("Sohja" -> "Shoja, Kullu, Himachal Pradesh"). It is asked only when the geocoder finds nothing, or
when a stop lands far from the rest of the trip (a same-named village in another state). Its answers are
cached and only accepted when they name an Indian state and then geocode.
"""

from __future__ import annotations

import logging
import statistics

from pydantic import BaseModel

from mcp_servers.common.geocode import Place, geocode, haversine_km, norm, state_of
from mcp_servers.common.http import cache

from . import llm, prompts

log = logging.getLogger("places")
TTL = 30 * 86_400
OUTLIER_KM = 700  # a stop this far from the trip's other stops is probably the wrong same-named place


class _Fix(BaseModel):
    input: str
    canonical: str


class _Fixes(BaseModel):
    places: list[_Fix]


def _ck(name: str, context: list[str]) -> str:
    return f"llmplace:{norm(name)}|{norm(' '.join(sorted(context)))}"


async def normalize_places(names: list[str], context: list[str] | None = None) -> dict[str, str]:
    """{typed name: "Place, District, State"} for the names the LLM could place. Empty when AI is off."""
    context = [c for c in (context or []) if c]
    out: dict[str, str] = {}
    todo = []
    for n in dict.fromkeys(x.strip() for x in names if x and x.strip()):
        if (hit := cache().get(_ck(n, context))) is not None:
            if hit:
                out[n] = hit
        else:
            todo.append(n)
    if not todo or not llm.available():
        return out
    user = f"Trip places (context): {', '.join(context) or 'none'}\nFix these: {todo}"
    try:
        res = await llm.complete_json("extractor", [{"role": "system", "content": prompts.PLACES},
                                                    {"role": "user", "content": user}], _Fixes)
    except Exception as e:  # LLM down or bad JSON: resolution carries on without it
        log.warning("place normaliser failed: %s", e)
        return out
    fixed = {f.input.strip(): f.canonical.strip() for f in res.places}
    for n in todo:
        c = fixed.get(n, "")
        good = c if c and state_of(c) and c.split(",")[0].strip() else ""  # must name an Indian state
        cache().set(_ck(n, context), good, TTL)  # "" = asked, nothing usable (don't ask again)
        if good:
            out[n] = good
    return out


async def _try(name: str) -> Place | None:
    try:
        return await geocode(name)
    except ValueError:
        return None


async def resolve(name: str, context: list[str] | None = None) -> tuple[Place, str]:
    """(place, the name that found it). Falls back to the LLM's spelling when the geocoder finds nothing.
    Raises ValueError when neither works."""
    if p := await _try(name):
        return p, name
    fixed = (await normalize_places([name], context)).get(name.strip())
    if fixed and norm(fixed) != norm(name) and (p := await _try(fixed)):
        log.info("resolved %r as %r", name, fixed)
        return p, fixed
    raise ValueError(f"Could not find a place called {name!r}")


async def resolve_trip(names: list[str]) -> list[tuple[str, Place | None]]:
    """Resolve a trip's places together ([origin, *stops]): (name to use, place or None when not found).
    Stops that land far from all the other stops are re-checked with the LLM in the trip's context, and
    replaced when its spelling resolves closer to them (a "Jibhi" in the wrong state)."""
    out: list[tuple[str, Place | None]] = []
    for n in names:
        try:
            p, used = await resolve(n, [x for x in names if x != n])
            out.append((used, p))
        except ValueError:
            out.append((n, None))
    stops = [(i, p) for i, (_, p) in enumerate(out) if i > 0 and p]
    if len(stops) < 3:
        return out
    suspects = []
    for i, p in stops:
        others = [q for j, q in stops if j != i]
        lat, lon = statistics.median(q.lat for q in others), statistics.median(q.lon for q in others)
        if haversine_km(p.lat, p.lon, lat, lon) > OUTLIER_KM:
            suspects.append((i, (lat, lon), haversine_km(p.lat, p.lon, lat, lon)))
    if not suspects:
        return out
    fixes = await normalize_places([names[i] for i, *_ in suspects], names)
    for i, (lat, lon), far in suspects:
        fixed = fixes.get(names[i].strip())
        if fixed and norm(fixed) != norm(out[i][0]) and (p := await _try(fixed)):
            if haversine_km(p.lat, p.lon, lat, lon) < far:
                log.info("re-resolved outlier %r as %r", names[i], fixed)
                out[i] = (fixed, p)
    return out


async def suggestions(name: str, limit: int = 4) -> list[str]:
    """ "Name, State" labels for "did you mean": Mappls Autosuggest when configured, else Ola."""
    from mcp_servers.common import mappls, ola

    if mappls._key():
        out: list[str] = []
        for s in await mappls.textsearch(name) + await mappls.autosuggest(name):
            label = f"{s['names'][0]}, {s['state']}" if s.get("state") else s["names"][0]
            if label not in out:
                out.append(label)
        if out:
            return out[:limit]
    return await ola.suggestions(name, limit)
