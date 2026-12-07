from datetime import date

import pytest

from backend.app.models import CostBand, Leg, Mode, RouteOption, TripRequest


def test_days_filled_from_dates():
    r = TripRequest(origin="Delhi", start_date=date(2027, 7, 3), return_date=date(2027, 7, 7))
    assert r.days == 5


def test_return_before_start_rejected():
    with pytest.raises(ValueError):
        TripRequest(origin="Delhi", start_date=date(2027, 7, 7), return_date=date(2027, 7, 3))


def test_missing_fields():
    assert TripRequest(origin="Pune").missing_fields() == ["start_date", "days_or_return_date", "budget_inr"]


def test_route_total_cost():
    legs = [
        Leg(mode=Mode.train, from_place="Delhi", to_place="Dehradun", cost=CostBand(low_inr=500, high_inr=1500)),
        Leg(mode=Mode.cab, from_place="Dehradun", to_place="Mussoorie", cost=CostBand(low_inr=1200, high_inr=1800)),
    ]
    total = RouteOption(label="Cheapest", legs=legs).total_cost
    assert (total.low_inr, total.high_inr, total.mid) == (1700, 3300, 2500)
