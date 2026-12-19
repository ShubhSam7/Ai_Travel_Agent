"""Rail search over data/rail.db (built by scripts/load_rail.py).

RailSource is the seam for swapping in a fresher timetable later; everything returned carries
`data_as_of` so agents can warn the user and point to IRCTC for live availability.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from urllib.parse import quote

from backend.app.models import Leg, Mode
from mcp_servers.common import fares
from mcp_servers.common.geocode import Place, haversine_km
from mcp_servers.common.knowledge import load_yaml

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "rail.db"
IRCTC_URL = "https://www.irctc.co.in/nget/train-search"
CLASS_ORDER = ["2S", "SL", "CC", "3E", "3A", "2A", "1A"]


@dataclass
class Station:
    code: str
    name: str
    state: str | None
    lat: float | None
    lon: float | None
    halting_trains: int = 0
    distance_km: float | None = None


class RailSource:
    def __init__(self, path: Path = DB_PATH):
        if not path.exists():
            raise FileNotFoundError(f"{path} missing — run: uv run python scripts/load_rail.py")
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row

    @cached_property
    def meta(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.db.execute("SELECT key, value FROM meta")}

    @cached_property
    def _halts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.db.execute(
            "SELECT station_code, COUNT(DISTINCT train_number) FROM stops WHERE is_halt GROUP BY station_code")}

    def _station(self, r: sqlite3.Row, ref: Place | None = None) -> Station:
        d = haversine_km(ref.lat, ref.lon, r["lat"], r["lon"]) if ref and r["lat"] is not None else None
        return Station(r["code"], r["name"].title(), r["state"], r["lat"], r["lon"], self._halts.get(r["code"], 0),
                       round(d, 1) if d is not None else None)

    def get(self, code: str) -> Station | None:
        r = self.db.execute("SELECT * FROM stations WHERE code=?", (code.upper(),)).fetchone()
        return self._station(r) if r else None

    def search(self, query: str, limit: int = 10) -> list[Station]:
        q = query.strip()
        rows = self.db.execute(
            "SELECT * FROM stations WHERE code = ? OR name LIKE ? OR name LIKE ?",
            (q.upper(), f"{q}%", f"% {q}%"),
        ).fetchall()
        st = [self._station(r) for r in rows]
        return sorted(st, key=lambda s: (s.code != q.upper(), -s.halting_trains))[:limit]

    def near(self, place: Place, radius_km: float = 25, limit: int = 8, min_trains: int = 3) -> list[Station]:
        dlat = radius_km / 111
        rows = self.db.execute(
            "SELECT * FROM stations WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
            (place.lat - dlat, place.lat + dlat, place.lon - dlat * 1.3, place.lon + dlat * 1.3),
        ).fetchall()
        st = [s for s in (self._station(r, place) for r in rows)
              if s.distance_km is not None and s.distance_km <= radius_km and s.halting_trains >= min_trains]
        # Busy stations first, nearer ones break ties
        return sorted(st, key=lambda s: (-s.halting_trains, s.distance_km))[:limit]

    def trains_between(self, from_codes: list[str], to_codes: list[str], limit: int = 15) -> list[dict]:
        if not from_codes or not to_codes:
            return []
        fq, tq = ",".join("?" * len(from_codes)), ",".join("?" * len(to_codes))
        rows = self.db.execute(f"""
            SELECT a.train_number num, t.name, t.type, t.classes,
                   a.station_code from_code, b.station_code to_code, a.seq s1, b.seq s2,
                   a.day d1, a.dep_min dep, b.day d2, b.arr_min arr
            FROM stops a
            JOIN stops b ON b.train_number = a.train_number AND b.seq > a.seq
            JOIN trains t ON t.number = a.train_number
            WHERE a.station_code IN ({fq}) AND b.station_code IN ({tq})
              AND a.is_halt AND b.is_halt AND a.dep_min IS NOT NULL AND b.arr_min IS NOT NULL
        """, [*from_codes, *to_codes]).fetchall()
        best: dict[str, dict] = {}
        for r in rows:
            dur = (r["d2"] - r["d1"]) * 1440 + r["arr"] - r["dep"]
            if dur <= 0:
                continue
            # Same train can match several stations in one city: board at the earliest stop on its
            # route (usually the main terminal, more seat quota) and get off at the first stop reached.
            cur = best.get(r["num"])
            if cur is None or (r["s1"], r["s2"]) < (cur["s1"], cur["s2"]):
                best[r["num"]] = {**dict(r), "duration_min": dur}
        return sorted(best.values(), key=lambda x: x["duration_min"])[:limit]


def looks_like_code(s: str) -> bool:
    return bool(re.fullmatch(r"[A-Z]{2,5}", s.strip()))


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def to_legs(src: RailSource, trains: list[dict], classes: list[str] | None = None) -> list[dict]:
    factor = load_yaml("fares.yaml")["rail"]["rail_km_factor"]
    out = []
    for t in trains:
        a, b = src.get(t["from_code"]), src.get(t["to_code"])
        km = t.get("km") or (haversine_km(a.lat, a.lon, b.lat, b.lon) * factor if a and b and a.lat and b.lat else None)
        avail = [c for c in CLASS_ORDER if c in (t["classes"] or "").split(",")] or ["2S"]
        if "SL" in avail or "3A" in avail:
            avail = [c for c in avail if c != "2S"]
        if classes:
            avail = [c for c in avail if c in classes] or avail
        fare_by_class = {c: fares.rail_fare(c, km).model_dump() for c in avail} if km else {}
        cheapest = fares.rail_fare(avail[0], km) if km else None
        arrive_day = t["d2"] - t["d1"]
        leg = Leg(
            mode=Mode.train, from_place=f"{a.name if a else t.get('from_name') or t['from_code']} ({t['from_code']})",
            to_place=f"{b.name if b else t.get('to_name') or t['to_code']} ({t['to_code']})",
            depart=_hhmm(t["dep"]), duration_min=t["duration_min"],
            cost=cheapest or fares.rail_fare("SL", 300), operator=f"{t['num']} {t['name']}",
            booking_url=IRCTC_URL,
            notes=f"Arrives {_hhmm(t['arr'])}" + (f" (+{arrive_day} day)" if arrive_day else "")
            + f" · classes: {', '.join(avail)} · "
            + (t.get("source_note") or f"timetable as of {src.meta.get('data_as_of')}, verify before booking"),
        )
        out.append({**leg.model_dump(exclude_none=True), "fare_by_class": fare_by_class,
                    "approx_km": round(km) if km else None,
                    "days_per_week": len(t.get("board_days") or []) or None,
                    "verify_url": "https://www.google.com/search?q=" + quote(f"train {t['num']} {t['name']} timetable")})
    return out
