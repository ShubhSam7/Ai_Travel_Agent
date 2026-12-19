"""Place resolution for trips: the geocoder (mcp_servers/common/geocode.py) plus an LLM clean-up step.

The LLM turns typos and bare village names into "Place, District, State" using the trip's other stops as
context ("Sohja" -> "Shoja, Kullu, Himachal Pradesh"). It is asked only when the geocoder finds nothing, or
when a stop lands far from the rest of the trip (a same-named village in another state). Its answers are
cached and only accepted when they name an Indian state and then geocode.
"""

from __future__ import annotations

import asyncio
import logging
import statistics
from collections import Counter
from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from mcp_servers.common.geocode import Place, _state_ok, geocode, haversine_km, norm, region_of, region_place, state_of
from mcp_servers.common.http import cache
from mcp_servers.common.knowledge import load_yaml

from . import llm, prompts

log = logging.getLogger("places")
TTL = 30 * 86_400
OUTLIER_KM = 600  # a stop this far from the trip's other stops is probably the wrong same-named place
OTHER_STATE_KM = 300  # ...or this far, when the others all share a state it isn't in
Lookup = Callable[[str], Awaitable[Place]]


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


async def _try(name: str, lookup: Lookup | None = None) -> Place | None:
    try:
        return await (lookup or geocode)(name)
    except Exception as e:  # noqa: BLE001 — not found, or a map service is down: either way, no place
        log.info("place %r not found: %s", name, e)
        return None


def _centre(ps: list[Place]) -> tuple[float, float]:
    return statistics.median(p.lat for p in ps), statistics.median(p.lon for p in ps)


def cluster_state(ps: list[Place]) -> str | None:
    """The state a trip is clearly in: shared by at least two of these stops and by most of them."""
    if not (top := Counter(p.state for p in ps if p.state).most_common(1)):
        return None
    state, n = top[0]
    return state if n >= 2 and n > len(ps) / 2 else None


def well_known(name: str, p: Place) -> bool:
    """Is `p` surely what `name` means, however far from the other stops? The traveller typed its state, or it's a
    curated place or an airport city. Srinagar after Pune and Mumbai is a long trip, not a mistake."""
    if p.country_code not in (None, "IN"):
        return False
    if typed := state_of(name.partition(",")[2]):
        return _state_ok(typed, p.state)
    q, seasons = norm(name.partition(",")[0]), load_yaml("seasons.yaml")
    if p.region:
        return False
    known = {norm(k): v for k, v in seasons.get("known_places", {}).items()}
    known |= {norm(k): v[2] for k, v in seasons.get("place_coords", {}).items()}
    known |= {norm(k): k for k in seasons.get("state_anchors", {})}
    if q in known:
        return _state_ok(known[q], p.state)
    return any(norm(a["name"].split(" (")[0]) == q and haversine_km(p.lat, p.lon, a["lat"], a["lon"]) < 80
               for a in load_yaml("airports.yaml"))


def misplaced(names: list[str], stops: list[Place | None]) -> list[tuple[int, float, str | None]]:
    """Stops that don't belong with the rest of the trip: (index, km from the others' centre, the others' state).
    Needs at least two others to compare with; `names` is what the traveller typed for each."""
    out = []
    for i, p in enumerate(stops):
        others = [q for j, q in enumerate(stops) if j != i and q]
        if p is None or len(others) < 2:
            continue
        far, state = haversine_km(p.lat, p.lon, *_centre(others)), cluster_state(others)
        # The others must hold together themselves, or a good stop gets blamed for a bad neighbour.
        if sum(haversine_km(q.lat, q.lon, *_centre(others)) <= OUTLIER_KM for q in others) <= len(others) / 2:
            continue
        abroad = p.country_code not in (None, "IN") and all(q.country_code in (None, "IN") for q in others)
        elsewhere = bool(state and far > OTHER_STATE_KM and not _state_ok(state, p.state))
        if (far > OUTLIER_KM or elsewhere or abroad) and not well_known(names[i], p):
            out.append((i, far, state))
    return sorted(out, key=lambda x: -x[1])


async def reresolve(name: str, current: Place, others: list[Place], lookup: Lookup | None = None) -> tuple[str, Place] | None:
    """Find a misplaced stop again, this time held to the trip's own state: "{stop}, {state}", then the LLM with the
    trip as context. None when nothing closer turns up, so a real far-away stop is never swapped for a guess."""
    centre, state = _centre(others), cluster_state(others)
    far = haversine_km(current.lat, current.lon, *centre)
    bare = name.partition(",")[0].split(" (")[0].strip()

    def fits(p: Place | None) -> bool:
        return bool(p and haversine_km(p.lat, p.lon, *centre) < min(far, OUTLIER_KM))

    if fits(p := region_place(bare, centre, state)):
        return p.label, p
    if state and fits(p := await _try(f"{bare}, {state}", lookup)) and _state_ok(state, p.state):
        return f"{bare}, {state}", p
    fixed = (await normalize_places([bare], [q.query for q in others])).get(bare)
    if fixed and fits(p := await _try(fixed, lookup)):
        return fixed, p
    return None


async def resolve(name: str, context: list[str] | None = None, lookup: Lookup | None = None) -> tuple[Place, str]:
    """(place, the name that found it). A region becomes its base town closest to the `context` places; a name the
    geocoder can't find falls back to the LLM's spelling. Raises ValueError when neither works."""
    if region_of(name):
        near = [p for p in await asyncio.gather(*(_try(c, lookup) for c in context or [] if not region_of(c))) if p]
        p = region_place(name, _centre(near) if near else None, cluster_state(near))
        return p, p.label
    if p := await _try(name, lookup):
        return p, name
    fixed = (await normalize_places([name], context)).get(name.strip())
    if fixed and norm(fixed) != norm(name) and (p := await _try(fixed, lookup)):
        log.info("resolved %r as %r", name, fixed)
        return p, fixed
    raise ValueError(f"Could not find a place called {name!r}")


async def resolve_trip(names: list[str], lookup: Lookup | None = None) -> list[tuple[str, Place | None]]:
    """Resolve a trip's places together ([origin, *stops]): (name to use, place or None when not found).
    Regions become a base town near the other stops, and a stop that lands away from the others (a "Jibhi" in
    Uttar Pradesh on a Himachal trip) is looked up again in their state."""
    async def one(i: int) -> tuple[str, Place | None]:
        # A region is placed by the trip's other stops; the origin only counts when there are none.
        others = [x for j, x in enumerate(names) if j != i and (j > 0 or len(names) <= 2)]
        context = others if region_of(names[i]) else [x for x in names if x != names[i]]
        try:
            p, used = await resolve(names[i], context, lookup)
            return used, p
        except ValueError:
            return names[i], None

    out = list(await asyncio.gather(*(one(i) for i in range(len(names)))))
    for i, *_ in misplaced([n for n, _ in out[1:]], [p for _, p in out[1:]]):
        k = i + 1
        others = [p for j, (_, p) in enumerate(out) if j not in (0, k) and p]
        if better := await reresolve(names[k], out[k][1], others, lookup):
            log.info("re-resolved outlier %r as %r", names[k], better[0])
            out[k] = better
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
