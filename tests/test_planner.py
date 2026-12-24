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
    assert rich.stops[0].left_out == ["Rafting point"]
    assert "Rafting point" not in [a.name for a in rich.stops[0].activities]
    assert any(w.startswith("Left out 1 place") for w in rich.warnings)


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


# ---------------------------------------------------------------- routes: road legs around trains

DHARAMSHALA = Place("Dharamshala", 32.2201, 76.3201, "Himachal Pradesh", "IN")
LALITPUR = Place("Lalitpur", 24.69, 78.419, "Uttar Pradesh", "IN")


def _fake_road(km=None):
    """Road distance = straight line × 1.3 between the two places (or a fixed km)."""
    async def road_route(a, b, month=None, fixed=km):
        km = fixed or round(planner.haversine_km(a.lat, a.lon, b.lat, b.lon) * 1.3)
        mk = lambda mode, op, cost: Leg(mode=mode, from_place=a.label, to_place=b.label, duration_min=int(km * 1.5),
                                        cost=CostBand(low_inr=cost, high_inr=cost), operator=op).model_dump()
        return {"distance_km": km, "drive_hours": round(km / 40, 1), "notes": [],
                "cab_options": [mk(Mode.cab, c, km * 12) for c in ("hatchback", "sedan", "suv")],
                "bus_options": [mk(Mode.bus, "ordinary", km * 2), mk(Mode.bus, "ac_sleeper", km * 4)]}
    return road_route


def _train(to_place):
    return Leg(mode=Mode.train, from_place="Lalitpur (LAR)", to_place=to_place, duration_min=900, depart="20:16",
               cost=CostBand(low_inr=700, high_inr=900), operator="12919 Malwa SF Express",
               notes="Arrives 12:27 (+1 day) · classes: SL, 3A · live timetable (RailRadar)").model_dump()


async def _options(monkeypatch, to_place, road_km=None):
    async def trains_between(*a, **k):
        return {"trains": [_train(to_place)], "origin_stations": ["Lalitpur (LAR)"],
                "destination_stations": ["Pathankot (PTK)"]}
    monkeypatch.setattr(planner.rail, "trains_between", trains_between)
    monkeypatch.setattr(planner.geo, "road_route", _fake_road(road_km))
    return await planner.transport_options("Lalitpur", LALITPUR, "Dharamshala", DHARAMSHALA, 4)


async def test_train_gets_ordinary_bus_onward_from_the_station(monkeypatch):
    opts = await _options(monkeypatch, "Pathankot Cantt (PTKC)")
    train = next(o for o in opts if o.legs[0].mode is Mode.train)
    assert [l.mode for l in train.legs] == [Mode.train, Mode.bus] and train.legs[1].operator == "ordinary"


async def test_renamed_station_falls_back_to_the_station_searched(monkeypatch):
    # "Martyr ... Kathua (MSKT)" isn't in the 2016 list: the onward road leg starts from PTK instead of vanishing.
    opts = await _options(monkeypatch, "Martyr Cptn Sunil Kr Choudhary Kathua (MSKT)")
    train = next(o for o in opts if o.legs[0].mode is Mode.train)
    assert train.legs[-1].mode is Mode.bus and train.legs[-1].from_place.startswith("Pathankot")


async def test_short_road_trip_is_a_daytime_bus_not_a_sleeper(monkeypatch):
    opts = await _options(monkeypatch, "Pathankot Cantt (PTKC)", road_km=66)
    bus = next(l for o in opts for l in o.legs if o.legs == [l] and l.mode is Mode.bus)
    assert bus.operator == "ordinary" and "daytime" in bus.notes and "sleeper" not in bus.notes.lower()


async def test_hub_route_is_door_to_door_with_a_station_change(monkeypatch):
    kaziranga = Place("Kaziranga", 26.589, 93.408, "Assam", "IN")
    t1 = Leg(mode=Mode.train, from_place="Lalitpur (LAR)", to_place="Aishbagh (ASH)", duration_min=427, depart="08:13",
             cost=CostBand(low_inr=500, high_inr=700), operator="12107 Sitapur SF Express",
             notes="Arrives 15:20 · classes: SL, 3A · live timetable (RailRadar)").model_dump()
    t2 = Leg(mode=Mode.train, from_place="Lucknow (LKO)", to_place="Furkating Jn (FKG)", duration_min=2300, depart="17:40",
             cost=CostBand(low_inr=800, high_inr=1100), operator="15910 Avadh Assam Express",
             notes="Arrives 08:00 (+2 day) · classes: SL, 3A · live timetable (RailRadar)").model_dump()

    async def trains_between(*a, **k):
        return {"trains": [], "origin_stations": ["Lalitpur (LAR)"], "destination_stations": ["Furkating Jn (FKG)"],
                "via_hubs": [{"hub": "Lucknow (LKO)", "wait_min": 140, "long_wait": False, "total_min": 2867, "trains": [t1, t2]}]}

    monkeypatch.setattr(planner.rail, "trains_between", trains_between)
    monkeypatch.setattr(planner.geo, "road_route", _fake_road())
    opts = await planner.transport_options("Lalitpur", LALITPUR, "Kaziranga", kaziranga, 3)
    hub = next(o for o in opts if any(l.operator == "Change trains" for l in o.legs))
    assert [l.mode for l in hub.legs] == [Mode.train, Mode.walk, Mode.train, Mode.bus]
    wait = hub.legs[1]
    assert wait.duration_min == 140 and "change stations: Aishbagh → Lucknow" in wait.notes
