"""Weather + season logic, kept free of MCP so it is easy to unit-test.

Data: Open-Meteo (free, no API key) — geocoding, forecast and historical archive.
Knowledge: data/seasons.yaml (curated India rules).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date
from typing import Any

from backend.app.models import SeasonVerdict
from mcp_servers.common.geocode import GEOCODE_URL, Place, geocode  # noqa: F401 (re-exported)
from mcp_servers.common.http import fetch_json
from mcp_servers.common.knowledge import load_yaml

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


@dataclass
class MonthNormals:
    avg_max_c: float
    avg_min_c: float
    avg_rain_mm: float  # average monthly total
    rainy_days: float   # average days with > 2.5 mm


def load_seasons() -> dict[str, Any]:
    return load_yaml("seasons.yaml")


async def forecast(place: Place, days: int = 7) -> list[dict[str, Any]]:
    data = await fetch_json(
        FORECAST_URL,
        params={
            "latitude": place.lat,
            "longitude": place.lon,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max",
            "forecast_days": max(1, min(days, 16)),
            "timezone": "auto",
        },
        ttl=3600,
    )
    d = data["daily"]
    return [
        {
            "date": d["time"][i],
            "max_c": d["temperature_2m_max"][i],
            "min_c": d["temperature_2m_min"][i],
            "rain_mm": d["precipitation_sum"][i],
            "rain_chance_pct": d["precipitation_probability_max"][i],
        }
        for i in range(len(d["time"]))
    ]


async def month_normals(place: Place, month: int, years: int = 5) -> MonthNormals:
    """Average a month over the last `years` complete years from the Open-Meteo archive."""
    last_year = date.today().year - 1
    data = await fetch_json(
        ARCHIVE_URL,
        params={
            "latitude": round(place.lat, 2),
            "longitude": round(place.lon, 2),
            "start_date": f"{last_year - years + 1}-01-01",
            "end_date": f"{last_year}-12-31",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
            "timezone": "auto",
        },
        ttl=30 * 86_400,
        timeout=60,
    )
    return normals_from_daily(data["daily"], month)


def normals_from_daily(daily: dict[str, list], month: int) -> MonthNormals:
    maxes, mins, rain_by_year, rainy_by_year = [], [], {}, {}
    for i, day in enumerate(daily["time"]):
        y, m = int(day[:4]), int(day[5:7])
        if m != month:
            continue
        if (v := daily["temperature_2m_max"][i]) is not None:
            maxes.append(v)
        if (v := daily["temperature_2m_min"][i]) is not None:
            mins.append(v)
        p = daily["precipitation_sum"][i] or 0.0
        rain_by_year[y] = rain_by_year.get(y, 0.0) + p
        rainy_by_year[y] = rainy_by_year.get(y, 0) + (1 if p > 2.5 else 0)
    if not maxes:
        raise ValueError("No archive data for that month")
    return MonthNormals(
        avg_max_c=round(statistics.mean(maxes), 1),
        avg_min_c=round(statistics.mean(mins), 1),
        avg_rain_mm=round(statistics.mean(rain_by_year.values()), 1),
        rainy_days=round(statistics.mean(rainy_by_year.values()), 1),
    )


def canonical_interests(interests: list[str]) -> set[str]:
    aliases = load_seasons().get("interest_aliases", {})
    out = set()
    for raw in interests:
        key = raw.strip().lower()
        out.add(aliases.get(key, key))
    return out


def score_season(place: Place, month: int, normals: MonthNormals | None, interests: list[str]) -> SeasonVerdict:
    """Combine curated regional rules with measured climate normals into a 0-10 verdict."""
    seasons = load_seasons()
    region = seasons["regions"].get(place.state or "", seasons["defaults"])
    score = float(region["base"][month - 1])
    reasons: list[str] = list(region.get("notes", {}).get(month, []))
    if place.state not in seasons["regions"]:
        reasons.append(f"No curated rules for {place.state or 'this region'} yet — score is climate-based")

    if normals:
        if normals.avg_rain_mm > 500:
            score -= 2
            reasons.append(f"Very wet: ~{normals.avg_rain_mm:.0f} mm rain over ~{normals.rainy_days:.0f} days")
        elif normals.avg_rain_mm > 200:
            score -= 1
            reasons.append(f"Rainy: ~{normals.avg_rain_mm:.0f} mm over ~{normals.rainy_days:.0f} days")
        if normals.avg_max_c >= 38:
            score -= 2
            reasons.append(f"Hot: average highs {normals.avg_max_c:.0f}°C")
        if normals.avg_min_c <= -5:
            score -= 1
            reasons.append(f"Freezing nights: average lows {normals.avg_min_c:.0f}°C")

    closed = region.get("closed", {})
    for interest in sorted(canonical_interests(interests)):
        if month in closed.get(interest, []):
            score -= 2
            reasons.append(f"'{interest}' is usually closed or unsafe this month")

    score_i = max(0, min(10, round(score)))
    label = "Ideal" if score_i >= 8 else "Good" if score_i >= 6 else "Mixed" if score_i >= 4 else "Avoid"
    return SeasonVerdict(
        place=f"{place.name}, {place.state}" if place.state else place.name,
        month=month,
        score=score_i,
        label=label,
        reasons=reasons,
        avg_max_c=normals.avg_max_c if normals else None,
        avg_min_c=normals.avg_min_c if normals else None,
        avg_rain_mm=normals.avg_rain_mm if normals else None,
    )
