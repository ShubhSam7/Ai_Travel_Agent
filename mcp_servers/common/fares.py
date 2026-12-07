"""Distance → cost band helpers driven by data/fares.yaml."""

from __future__ import annotations

from backend.app.models import CostBand

from .knowledge import load_yaml


def _band(per_km: list[float], km: float, minimum: float = 0, base: list[float] | None = None) -> CostBand:
    b0, b1 = base or (0, 0)
    lo = max(minimum, b0 + per_km[0] * km)
    hi = max(minimum, b1 + per_km[1] * km)
    return CostBand(low_inr=round(lo, -1), high_inr=round(hi, -1))


def rail_fare(cls: str, km: float) -> CostBand:
    f = load_yaml("fares.yaml")["rail"][cls]
    return _band(f["per_km"], km, f["min"])


def bus_fare(kind: str, km: float) -> CostBand:
    f = load_yaml("fares.yaml")["bus"][kind]
    return _band(f["per_km"], km, f["min"])


def cab_fare(car: str, km: float, one_way: bool = True) -> CostBand:
    f = load_yaml("fares.yaml")["cab"]
    billable = km * (1.6 if one_way and km > 80 else 1.0)  # outstation one-way usually charges part of the return
    return _band(f[car]["per_km"], billable)


def flight_fare(km: float) -> CostBand:
    f = load_yaml("fares.yaml")["flight"]
    return _band(f["per_km"], km, base=f["base"])


def stay_band(kind: str, peak: bool = False) -> CostBand:
    f = load_yaml("fares.yaml")["stay_per_night"]
    lo, hi = f.get(kind, f["hotel"])
    m = f["peak_multiplier"] if peak else 1.0
    return CostBand(low_inr=round(lo * m, -1), high_inr=round(hi * m, -1))
