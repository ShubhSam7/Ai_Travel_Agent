"""Score the route the planner proposes for evals/requests.yaml, with the real AI and maps. Nothing is saved to the app.

    uv run python scripts/eval_trips.py [id ...]
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import planner  # noqa: E402
from backend.app.graph.agents.brain import propose_route  # noqa: E402
from backend.app.models import TripRequest  # noqa: E402
from backend.app.regions import in_words  # noqa: E402
from mcp_servers.common.geocode import _state_ok, geocode, haversine_km  # noqa: E402

PAUSE_S = 8  # the free AI tier counts tokens per minute


def problems(case: dict, stops: list) -> list[str]:
    states = in_words(case["wide"]).states if case.get("wide") else case.get("states")
    out = [f"{p.label} is outside" for _, p in stops if states and not any(_state_ok(s, p.state) for s in states)]
    out += [f"{p.label} was to be avoided" for _, p in stops if p.name in case.get("avoid", [])]
    ps = [p for _, p in stops]
    far = max((haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(ps, ps[1:])), default=0)
    if far > 120 * case["days"]:
        out.append(f"{far:.0f} km between two stops in {case['days']} days")
    return out


async def main(ids: list[str]) -> int:
    cases = [c for c in yaml.safe_load((ROOT / "evals/requests.yaml").read_text()) if not ids or c["id"] in ids]
    logging.disable(logging.INFO)
    good = 0
    for i, c in enumerate(cases):
        if i:
            await asyncio.sleep(PAUSE_S)
        req = TripRequest(origin=c["origin"], start_date=c["start"], days=c["days"], travelers=c["people"], description=c["text"])
        t = time.perf_counter()
        try:
            intent, (_, *stops) = await propose_route(req, planner.suggest_destinations(c["start"].month, [], None, top=99), geocode)
            bad, what = problems(c, stops), " → ".join(p.label for _, p in stops)
        except ValueError as e:
            bad, what = ["no route"], str(e)
        good += not bad
        print(f"{'ok  ' if not bad else 'FAIL'} {c['id']:<17} {time.perf_counter() - t:5.1f}s  {what}" + (f"   [{'; '.join(bad)}]" if bad else ""))
    print(f"\n{good}/{len(cases)} kept to the request")
    return 0 if good == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
