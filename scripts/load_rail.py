"""Download the datameet Indian Railways open dataset (≈99 MB, ODbL, snapshot from 2016)
and build data/rail.db (SQLite) used by the rail MCP server.

    uv run python scripts/load_rail.py            # download if missing, then build
    uv run python scripts/load_rail.py --rebuild  # rebuild db from existing files
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "datameet"
DB = ROOT / "data" / "rail.db"
BASE = "https://raw.githubusercontent.com/datameet/railways/master/"
FILES = ["stations.json", "trains.json", "schedules.json"]
CLASS_FLAGS = {"sleeper": "SL", "third_ac": "3A", "second_ac": "2A", "first_ac": "1A", "chair_car": "CC", "first_class": "FC"}


def download() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120, follow_redirects=True) as c:
        for name in FILES:
            dest = RAW / name
            if dest.exists() and dest.stat().st_size > 0:
                continue
            print(f"downloading {name} ...", flush=True)
            with c.stream("GET", BASE + name) as r:
                r.raise_for_status()
                tmp = dest.with_suffix(".part")
                with tmp.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                tmp.rename(dest)


def _minutes(t: str | None) -> int | None:
    if not t or t == "None":
        return None
    h, m, *_ = t.split(":")
    return int(h) * 60 + int(m)


def build() -> None:
    if DB.exists():
        DB.unlink()
    db = sqlite3.connect(DB)
    db.executescript("""
        CREATE TABLE stations (code TEXT PRIMARY KEY, name TEXT, state TEXT, lat REAL, lon REAL);
        CREATE TABLE trains (number TEXT PRIMARY KEY, name TEXT, type TEXT, from_code TEXT, to_code TEXT,
                             distance_km REAL, duration_min INTEGER, classes TEXT);
        CREATE TABLE stops (train_number TEXT, seq INTEGER, station_code TEXT, day INTEGER,
                            arr_min INTEGER, dep_min INTEGER, is_halt INTEGER, PRIMARY KEY (train_number, seq));
        CREATE INDEX stops_station ON stops(station_code);
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)

    stations = json.loads((RAW / "stations.json").read_text())["features"]
    rows = []
    for f in stations:
        p, g = f["properties"], f.get("geometry")
        if p["code"].startswith("XX-"):
            continue
        lon, lat = (g["coordinates"] if g else (None, None))
        rows.append((p["code"], p["name"], p.get("state"), lat, lon))
    db.executemany("INSERT OR IGNORE INTO stations VALUES (?,?,?,?,?)", rows)

    trains = json.loads((RAW / "trains.json").read_text())["features"]
    rows = []
    for f in trains:
        p = f["properties"]
        classes = ",".join(c for flag, c in CLASS_FLAGS.items() if p.get(flag))
        dur = (p.get("duration_h") or 0) * 60 + (p.get("duration_m") or 0)
        rows.append((p["number"], p["name"], p.get("type"), p.get("from_station_code"), p.get("to_station_code"),
                     p.get("distance"), dur or None, classes))
    db.executemany("INSERT OR IGNORE INTO trains VALUES (?,?,?,?,?,?,?,?)", rows)

    schedules = json.loads((RAW / "schedules.json").read_text())
    by_train: dict[str, list[dict]] = {}
    for s in schedules:
        by_train.setdefault(s["train_number"], []).append(s)
    rows = []
    for num, stops in by_train.items():
        def order(s: dict) -> tuple:
            t = _minutes(s["departure"]) if _minutes(s["departure"]) is not None else _minutes(s["arrival"])
            first = s["arrival"] in (None, "None")  # origin has no arrival time
            return (s.get("day") or 1, t if t is not None else 9999, not first)
        for seq, s in enumerate(sorted(stops, key=order)):
            arr, dep = _minutes(s["arrival"]), _minutes(s["departure"])
            # Pass-through stations appear with arrival == departure; real halts dwell ≥1 min (or are terminals).
            is_halt = arr is None or dep is None or dep != arr
            rows.append((num, seq, s["station_code"], s.get("day") or 1, arr, dep, int(is_halt)))
    db.executemany("INSERT OR IGNORE INTO stops VALUES (?,?,?,?,?,?,?)", rows)

    db.executemany("INSERT INTO meta VALUES (?,?)", [
        ("source", "datameet/railways (ODbL)"), ("data_as_of", "2016-08"),
        ("stations", str(db.execute("SELECT COUNT(*) FROM stations").fetchone()[0])),
        ("trains", str(db.execute("SELECT COUNT(*) FROM trains").fetchone()[0])),
        ("stops", str(len(rows))),
    ])
    db.commit()
    print(dict(db.execute("SELECT key, value FROM meta").fetchall()))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    if not args.rebuild:
        download()
    build()
    sys.exit(0)
