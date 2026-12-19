"""Rough flight options for long legs, without a flight API (live fares are expensive and fragile).

Picks a sensible airport at each end (data/airports.yaml), estimates air time and a fare band
(data/fares.yaml → flight), and links to Google Flights for real prices on the travel date. Two small
airports rarely have a direct flight, so that case is flagged as "likely 1 stop" with extra time and cost.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from urllib.parse import quote

from backend.app.models import CostBand

from .fares import flight_fare
from .geocode import Place, haversine_km
from .knowledge import load_yaml

MIN_KM = 700           # shorter legs: trains and roads win once airport time is counted
ROAD_KM = 800          # ...unless the road is this long (mountains, detours)
SEARCH_KM = 300        # airports considered around a place
CRUISE_KMPH = 700      # block speed incl. climb and descent
AIRPORT_MIN = 120      # check-in and security before, bags and exit after
CONNECTION_MIN = 150   # a change at a hub
CONNECTION_FARE = 1.25


@dataclass(frozen=True)
class Airport:
    code: str
    name: str
    lat: float
    lon: float
    tier: int  # 3 hub, 2 city, 1 regional

    @property
    def place(self) -> Place:
        return Place(f"{self.name} Airport", self.lat, self.lon, None, "IN")

    @property
    def label(self) -> str:
        return f"{self.name} ({self.code})"


def airports() -> list[Airport]:
    return [Airport(**a) for a in load_yaml("airports.yaml")]


def best_airport(p: Place) -> tuple[Airport, float] | None:
    """The airport a traveller would use: bigger airports win unless a smaller one is much closer
    (each tier is worth about 120 km of extra road). Returns it with its straight-line distance."""
    scored = []
    for a in airports():
        km = haversine_km(p.lat, p.lon, a.lat, a.lon)
        if km <= SEARCH_KM:
            scored.append((a.tier - km / 120, a, km))
    if not scored:
        return None
    _, a, km = max(scored, key=lambda s: s[0])
    return a, km


def _nonstop_likely(a: Airport, b: Airport) -> bool:
    """Hubs fly to every city airport; small airports mostly connect only to Delhi."""
    tiers = sorted((a.tier, b.tier))
    if tiers[1] == 3 and tiers[0] >= 2:
        return True
    return tiers[0] == 1 and "DEL" in (a.code, b.code)


@dataclass
class FlightEstimate:
    origin: Airport
    dest: Airport
    km: float
    minutes: int          # gate to gate plus airport time
    stops: int
    cost: CostBand        # per person
    booking_url: str
    notes: str


def estimate(a: Place, b: Place, on: dt.date | None = None, travelers: int = 1,
             road_km: float | None = None) -> FlightEstimate | None:
    """A flight between the airports nearest `a` and `b`, or None when it makes no sense: a short leg
    (under 700 km straight, unless the road is 800+ km, like Delhi -> Leh over the passes), no airport
    near one end, or both ends using the same airport."""
    straight = haversine_km(a.lat, a.lon, b.lat, b.lon)
    if straight < MIN_KM and not (road_km and road_km >= ROAD_KM and straight >= 300):
        return None
    fa, fb = best_airport(a), best_airport(b)
    if not fa or not fb or fa[0].code == fb[0].code:
        return None
    return between(fa[0], fb[0], on, travelers)


def between(o: Airport, d: Airport, on: dt.date | None = None, travelers: int = 1) -> FlightEstimate:
    """Time, fare band and booking link for a flight between two given airports."""
    km = haversine_km(o.lat, o.lon, d.lat, d.lon)
    stops = 0 if _nonstop_likely(o, d) else 1
    air = km / CRUISE_KMPH * 60 + 25
    minutes = round(air + AIRPORT_MIN + (CONNECTION_MIN if stops else 0))
    fare = flight_fare(km)
    if stops:
        fare = CostBand(low_inr=int(round(fare.low_inr * CONNECTION_FARE, -1)), high_inr=int(round(fare.high_inr * CONNECTION_FARE, -1)))
    when = f" on {on.isoformat()}" if on else ""
    who = f" for {travelers} adults" if travelers > 1 else ""
    url = "https://www.google.com/travel/flights?q=" + quote(f"Flights from {o.code} to {d.code}{when}{who}")
    notes = (f"~{km:.0f} km by air · {'likely 1 stop via a hub' if stops else 'non-stop flights likely'} · "
             f"time includes ~2 h at airports · fare is an estimate for booking 2-4 weeks ahead, check live prices")
    return FlightEstimate(o, d, km, minutes, stops, fare, url, notes)
