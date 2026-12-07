import datetime as dt

from backend.app import planner
from backend.app.models import (
    Activity, CostBand, Leg, Mode, RouteOption, SeasonVerdict, Stay, StayKind, StopPlan, StopRequest, TravelLeg, TripRequest,
)
from mcp_servers.common.geocode import Place


def _names(month, interests):
    return [d["name"] for d in planner.suggest_destinations(month, interests, top=6)]


def test_suggest_avoids_goa_water_in_monsoon_but_picks_it_in_december():
    assert "Goa" not in _names(7, ["water sports"])
    assert "Goa" in _names(12, ["beaches"])


def test_suggest_prefers_rain_shadow_for_july_trekking():
    top = _names(7, ["trekking"])[:3]
    assert "Leh" in top or "Spiti Valley" in top


def test_group_cost_cab_per_car_others_per_person():
    opt = RouteOption(label="x", legs=[
        Leg(mode=Mode.train, from_place="A", to_place="B", cost=CostBand(low_inr=500, high_inr=500)),
        Leg(mode=Mode.cab, from_place="B", to_place="C", cost=CostBand(low_inr=1000, high_inr=1000)),
    ])
    c = planner.group_cost(opt, travelers=5)
    assert c.low_inr == 500 * 5 + 1000 * 2  # 5 people → 2 cars


def _acts():
    return [
        Activity(name="Nag Tibba", category="trek", lat=30.58, lon=78.14, distance_km=16),
        Activity(name="Gun Hill", category="sightseeing", lat=30.46, lon=78.08, distance_km=0.6),
        Activity(name="Lake", category="nature", lat=30.47, lon=78.05, distance_km=1.2),
        Activity(name="Rafting point", category="water", lat=30.4, lon=78.1, distance_km=8, season_ok=False),
    ]


def _stop(name, nights, stays, acts=None, lat=30.46, lon=78.07):
    return StopPlan(name=name, lat=lat, lon=lon, nights=nights, activities=acts or [], stays=stays,
                    season=SeasonVerdict(place=name, month=10, score=9, label="Ideal"))


def _route(a, b):
    return RouteOption(label="Cheapest", legs=[
        Leg(mode=Mode.train, from_place=a, to_place=b, depart="06:50", cost=CostBand(low_inr=800, high_inr=900))])


def _stays():
    return [Stay(name="Budget Hostel", kind=StayKind.hostel, price_per_night=CostBand(low_inr=400, high_inr=1000)),
            Stay(name="Nice Hotel", kind=StayKind.hotel, price_per_night=CostBand(low_inr=1500, high_inr=4000))]


def _plan(budget, days=4, travelers=2):
    req = TripRequest(origin="Delhi", destination="Mussoorie", start_date=dt.date(2027, 10, 8),
                      days=days, budget_inr=budget, travelers=travelers)
    stops = [_stop("Mussoorie, Uttarakhand", days - 1, _stays(), _acts())]
    legs = [TravelLeg(from_name="Delhi", to_name="Mussoorie", options=[_route("NDLS", "DDN")]),
            TravelLeg(from_name="Mussoorie", to_name="Delhi", options=[_route("DDN", "NDLS")])]
    return planner.compose(req, stops, legs)


def test_compose_days_dates_and_trek_day():
    p = _plan(40000)
    assert [d.day for d in p.days] == [1, 2, 3, 4]
    assert p.days[0].date == dt.date(2027, 10, 8) and p.days[-1].title == "Head home"
    assert p.days[1].title.startswith("Trek day: Nag Tibba")
    assert all("Rafting point" not in " ".join(d.items) for d in p.days)  # closed this season


def test_compose_budget_picks_affordable_stay_and_warns():
    rich, poor = _plan(60000), _plan(6000)
    assert rich.days[0].stay == "Nice Hotel"
    assert poor.days[0].stay == "Budget Hostel"
    assert any(w.startswith("Over budget") for w in poor.warnings)
    assert any("Rafting point" in w for w in rich.warnings)


def test_prose_skips_listings():
    assert planner._prose("1 Cafe X, ☏ 123.\nEat momos. Try maggi. More.") == "Eat momos. Try maggi."


def test_multi_stop_days_and_travel_between_stops():
    req = TripRequest(origin="Delhi", stops=[{"place": "Manali", "nights": 2}, {"place": "Kasol", "nights": 1}],
                      start_date=dt.date(2027, 5, 1), budget_inr=50000, travelers=2)
    stops = [_stop("Manali, Himachal Pradesh", 2, _stays(), lat=32.24, lon=77.19),
             _stop("Kasol, Himachal Pradesh", 1, _stays(), lat=32.01, lon=77.31)]
    legs = [TravelLeg(from_name="Delhi", to_name="Manali", options=[_route("Delhi", "Manali")]),
            TravelLeg(from_name="Manali", to_name="Kasol", options=[_route("Manali", "Kasol")]),
            TravelLeg(from_name="Kasol", to_name="Delhi", options=[_route("Kasol", "Delhi")])]
    p = planner.compose(req, stops, legs)
    assert len(p.days) == 4  # 3 nights
    assert [d.title for d in p.days][0] == "Travel to Manali" and p.days[2].title == "Travel to Kasol"
    assert p.days[-1].title == "Head home" and p.days[2].date == dt.date(2027, 5, 3)
    assert p.destination == "Manali → Kasol"
    assert p.stops[1].arrive == dt.date(2027, 5, 3)
    assert p.cost_breakdown["Transport"].low_inr == 800 * 2 * 3


def test_allocate_nights():
    S = lambda n=None: StopRequest(place="Somewhere", nights=n)
    assert planner.allocate_nights([S(), S()], days=6) == [3, 2]
    assert planner.allocate_nights([S(2), S()], days=6) == [2, 3]
    assert planner.allocate_nights([S(1), S(1)], days=10) == [1, 1]  # explicit nights win
    assert planner.allocate_nights([S(), S(), S()], days=None) == [2, 2, 2]


def test_best_order_is_shortest_loop():
    from itertools import permutations

    from mcp_servers.common.geocode import haversine_km

    delhi = Place("Delhi", 28.6, 77.2, "Delhi", "IN")
    stops = [Place("Manali", 32.2, 77.2, "", ""), Place("Chandigarh", 30.7, 76.8, "", ""), Place("Shimla", 31.1, 77.2, "", "")]

    def loop(order):
        pts = [delhi, *[stops[i] for i in order], delhi]
        return sum(haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(pts, pts[1:]))

    best = planner.best_order(delhi, stops)
    assert loop(best) == min(loop(o) for o in permutations(range(3)))
    assert loop(best) < loop([0, 1, 2])  # the zig-zag order the user typed
