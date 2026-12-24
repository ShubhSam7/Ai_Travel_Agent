"""Live check of the trains a plan shows, using RailRadar (https://railradar.in/docs).

The offline 2016 timetable finds candidate trains for free. RailRadar is then asked about only the
few trains a plan actually shows: does it still exist, which days does it run, and what are today's
times at our two stations. One call per train number (`GET /v1/trains/{number}`), cached for 7 days,
and shared by every trip that shows that train.

Free plan: 500 calls a month and 30 a minute (the response headers say so; the docs say 100/10).
Below RAILRADAR_MIN_REMAINING calls left this month, checks are skipped and the planner carries on.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from typing import Any

import httpx

from backend.app import timeline
from backend.app.config import get_settings
from mcp_servers.common.http import cache

log = logging.getLogger("railradar")
BASE = "https://api.railradar.in/v1"
TTL = 7 * 86_400
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_quota: dict[str, int | None] = {"remaining": None}
_NOT_FOUND = {"missing": True}


async def train(number: str) -> dict | None:
    """RailRadar's train record ({train, route}), {"missing": True} if it doesn't exist any more,
    or None if we couldn't ask (no key, quota low, network/server error)."""
    s = get_settings()
    ck = f"railradar:train:{number}"
    if (hit := cache().get(ck)) is not None:
        return hit
    if not s.railradar_api_key:
        return None
    if _quota["remaining"] is not None and _quota["remaining"] < s.railradar_min_remaining:
        log.warning("RailRadar quota low (%s left this month), skipping %s", _quota["remaining"], number)
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{BASE}/trains/{number}", params={"haltsOnly": "true"},
                            headers={"Authorization": f"Bearer {s.railradar_api_key}"})
    except httpx.HTTPError as e:
        log.info("RailRadar %s failed: %s", number, e)
        return None
    if (left := r.headers.get("x-ratelimit-remaining-month")) and left.isdigit():
        _quota["remaining"] = int(left)
    if r.status_code == 404:
        cache().set(ck, _NOT_FOUND, TTL)
        return _NOT_FOUND
    if r.status_code != 200:
        code = (r.json().get("error") or {}).get("code") if "json" in r.headers.get("content-type", "") else None
        log.info("RailRadar %s → %s %s", number, r.status_code, code)
        if r.status_code in (401, 403):
            _quota["remaining"] = 0  # bad or revoked key: stop asking this run
        return None
    data = r.json().get("data") or {}
    cache().set(ck, data, TTL)
    return data


def _stop(route: list[dict], code: str) -> dict | None:
    return next((x for x in route if (x.get("station") or {}).get("code") == code), None)


def check(data: dict, from_code: str, to_code: str, on: dt.date | None) -> dict[str, Any]:
    """What RailRadar says about this train between our two stations on `on`."""
    if data.get("missing"):
        return {"status": "missing"}
    t, route = data.get("train") or {}, data.get("route") or []
    run_days = [d for d in DAYS if d in (t.get("runDays") or [])]
    a, b = _stop(route, from_code), _stop(route, to_code)
    out: dict[str, Any] = {"status": "ok", "run_days": run_days, "name": t.get("name")}
    if a and b and a.get("departure") and b.get("arrival"):
        d1, d2 = a.get("departureDay") or 1, b.get("arrivalDay") or 1
        h1, m1 = map(int, a["departure"].split(":"))
        h2, m2 = map(int, b["arrival"].split(":"))
        out |= {"depart": a["departure"], "arrive": b["arrival"], "plus_days": d2 - d1,
                "duration_min": (d2 - d1) * 1440 + (h2 * 60 + m2) - (h1 * 60 + m1)}
        # runDays are for the train's origin; shift to the day it reaches our boarding station.
        out["board_days"] = [DAYS[(DAYS.index(d) + d1 - 1) % 7] for d in run_days]
    else:
        out["status"] = "route_changed"  # no longer stops at one of our stations
    if on and out.get("board_days") is not None:
        out["runs_on_date"] = DAYS[on.weekday()] in out["board_days"]
    return out


def _days_text(days: list[str]) -> str:
    return "daily" if len(days) == 7 else ", ".join(d.title() for d in days)


async def verify_options(options: list, on: dt.date | None) -> list[str]:
    """Update train legs in place with RailRadar's current times and running days.
    `on` is the day the journey starts; a second train is checked for the day it really leaves.
    Returns warnings for trains that don't run on the travel date, or no longer exist."""
    legs = [(l, o.legs, i) for o in options for i, l in enumerate(o.legs)
            if l.mode.value == "train" and l.operator and "live timetable (RailRadar)" not in (l.notes or "")]
    numbers = {l.operator.split()[0] for l, *_ in legs}
    found = dict(zip(numbers, await asyncio.gather(*(train(n) for n in numbers))))
    warnings: list[str] = []
    for l, journey, i in legs:
        num = l.operator.split()[0]
        data = found.get(num)
        codes = [re.search(r"\(([A-Z]{2,5})\)\s*$", p) for p in (l.from_place, l.to_place)]
        if data is None or not all(codes):
            continue
        c = check(data, codes[0].group(1), codes[1].group(1), None)
        base = re.sub(r"\s*·\s*timetable as of [^·]*$", "", l.notes or "")
        if c["status"] == "missing":
            l.notes = f"{base} · ⚠ not in RailRadar's current timetable: may be discontinued, check IRCTC"
            warnings.append(f"Train {l.operator} may no longer run; check IRCTC before booking.")
            continue
        if c["status"] == "route_changed":
            now = f" (number now used by {c['name']})" if c.get("name") else ""
            l.notes = f"{base} · ⚠ RailRadar: this train no longer runs between these stations{now}, check IRCTC"
            warnings.append(f"Train {l.operator} no longer runs between these stations{now}; check IRCTC before booking.")
            continue
        l.depart, l.duration_min = c["depart"], c["duration_min"]
        if c.get("name"):
            l.operator = f"{num} {c['name']}"
        arr = f"Arrives {c['arrive']}" + (f" (+{c['plus_days']} day)" if c["plus_days"] else "")
        base = re.sub(r"^Arrives [^·]*?(?=\s*·|$)", arr, base)
        runs = f"runs {_days_text(c['board_days'])}"
        boards = on + dt.timedelta(days=timeline.schedule(journey)[i][0] // timeline.DAY) if on else None
        if boards and DAYS[boards.weekday()] not in c["board_days"]:
            day = boards.strftime("%a %d %b")
            runs = f"⚠ doesn't run on {day} ({runs})"
            warnings.append(f"Train {l.operator} doesn't leave on {day}; it {runs.split('(')[1].rstrip(')')}. "
                            "Shift the date or pick another option.")
        l.notes = f"{base} · {runs} · times checked live (RailRadar)"
    return warnings


# ------------------------------------------------------------------ live search: trains between stations

def classes_for(name: str, kind: str) -> str:
    """Coach classes from the train type (the between-stations endpoint doesn't list them)."""
    t = f"{name} {kind}".lower()
    if "vande bharat" in t:
        return "3A,2A,1A" if "sleeper" in t else "CC,EC"
    if "jan shatabdi" in t:
        return "2S,CC"
    if "shatabdi" in t or "tejas" in t and "rajdhani" not in t:
        return "CC,EC"
    if "garib rath" in t:
        return "3A,CC"
    if "humsafar" in t:
        return "3E,3A"
    if any(k in t for k in ("rajdhani", "duronto", " ac ", "a.c.")):
        return "3A,2A,1A"
    if any(k in t for k in ("passenger", "memu", "demu", "local")):
        return "2S"
    return "SL,3A,2A"


def _minutes(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


async def between(from_code: str, to_code: str, on: dt.date | None = None) -> list[dict] | None:
    """Current direct trains between two cities (all their stations), as rows for logic.to_legs.
    [] = RailRadar says there is no direct train; None = couldn't ask (no key, quota, error)."""
    s = get_settings()
    day = on.isoformat() if on else None
    ck = f"railradar:between2:{from_code}:{to_code}:{day}"
    if (hit := cache().get(ck)) is not None:
        return hit
    if not s.railradar_api_key or from_code == to_code:
        return None
    if _quota["remaining"] is not None and _quota["remaining"] < s.railradar_min_remaining:
        return None
    params = {"byCity": "true", **({"date": day} if day else {})}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{BASE}/trains/between/{from_code}/{to_code}", params=params,
                            headers={"Authorization": f"Bearer {s.railradar_api_key}"})
    except httpx.HTTPError as e:
        log.info("RailRadar between %s→%s failed: %s", from_code, to_code, e)
        return None
    if (left := r.headers.get("x-ratelimit-remaining-month")) and left.isdigit():
        _quota["remaining"] = int(left)
    if r.status_code != 200:
        log.info("RailRadar between %s→%s → %s", from_code, to_code, r.status_code)
        if r.status_code in (401, 403):
            _quota["remaining"] = 0
        return None
    rows = []
    for x in (r.json().get("data") or {}).get("trains") or []:
        t, a, b = x.get("train") or {}, x.get("from") or {}, x.get("to") or {}
        if not (a.get("departure") and b.get("arrival") and t.get("number")):
            continue
        d1, d2 = a.get("day") or 1, b.get("day") or 1
        dur = x.get("duration") or (d2 - d1) * 1440 + _minutes(b["arrival"]) - _minutes(a["departure"])
        # runDays are for the train's first station; shift to the day it leaves ours.
        shifted = {DAYS[(DAYS.index(d) + d1 - 1) % 7] for d in DAYS if d in (t.get("runDays") or [])}
        days = [d for d in DAYS if d in shifted]
        if on and days and DAYS[on.weekday()] not in days:
            continue  # doesn't leave our station on the travel date
        rows.append({
            "num": t["number"], "name": t.get("name", ""), "type": t.get("type"),
            "classes": classes_for(t.get("name", ""), t.get("type") or ""),
            "from_code": a["code"], "to_code": b["code"], "from_name": a.get("name"), "to_name": b.get("name"),
            "d1": d1, "dep": _minutes(a["departure"]), "d2": d2, "arr": _minutes(b["arrival"]),
            "duration_min": int(dur), "km": x.get("distance"),
            "board_days": days,
            "source_note": (f"leaves {_days_text(days)} · " if days else "") + "live timetable (RailRadar)",
        })
    rows.sort(key=lambda r: r["duration_min"])
    cache().set(ck, rows, 86_400)  # timetables change rarely; a day keeps quota use low
    return rows
