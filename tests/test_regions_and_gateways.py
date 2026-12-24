"""Two things a local would never get wrong: where Konkan is, and how to leave Lalitpur for Pune."""

import datetime as dt

import httpx
import pytest
import respx

from backend.app import gateways, places, planner
from backend.app.graph import graph as G
from backend.app.models import TripRequest
from mcp_servers.common import geocode as gc
from mcp_servers.common.geocode import Place, geocode, haversine_km
from mcp_servers.geo import logic as geo
from mcp_servers.rail import server as rail
from mcp_servers.weather import logic as weather
from tests.test_agents import models, run  # noqa: F401 — the fake reasoner
from tests.test_llm_layer import tools  # noqa: F401 — the stubbed-tools fixture

IN = [("Lalitpur", 24.69, 78.42, "Uttar Pradesh"), ("Pune", 18.52, 73.86, "Maharashtra"), ("Mumbai", 19.08, 72.88, "Maharashtra"),
      ("Dapoli", 17.76, 73.19, "Maharashtra"), ("Nashik", 20.0, 73.79, "Maharashtra")]


def open_meteo(request):
    """Like the real API: "Konkan" is only a hamlet in Azad Kashmir."""
    name, india = request.url.params["name"], request.url.params.get("countryCode") == "IN"
    rows = [{"name": n, "latitude": la, "longitude": lo, "admin1": st, "country_code": "IN", "population": 500_000}
            for n, la, lo, st in IN if n == name]
    if name in ("Konkan", "Zzkot") and not india:
        rows = [{"name": name, "latitude": 34.476, "longitude": 73.607, "admin1": "Azad Kashmir", "country_code": "PK"}]
    return httpx.Response(200, json={"results": rows})


@pytest.fixture
def maps(tools, monkeypatch):  # noqa: F811 — stubbed tools, but the real geocoder over a mocked map service
    monkeypatch.setattr(G, "geocode", geocode)
    with respx.mock(assert_all_called=False) as r:
        r.get(gc.GEOCODE_URL).mock(side_effect=open_meteo)
        yield r


# ------------------------------------------------------------------ regions

async def test_konkan_after_pune_and_mumbai_is_coastal_maharashtra(maps, models, monkeypatch):  # noqa: F811
    seen: dict[str, Place] = {}

    async def normals(p, month):
        seen[p.name] = p
        warm = p.lat < 22  # the weather archive answers for the coordinates it is given
        return weather.MonthNormals(avg_min_c=22 if warm else -3, avg_max_c=30 if warm else 4, avg_rain_mm=1, rainy_days=0)
    monkeypatch.setattr(weather, "month_normals", normals)
    req = TripRequest(origin="Lalitpur", stops=[{"place": p} for p in ("Pune", "Mumbai", "Konkan")],
                      start_date=dt.date(2027, 1, 10), days=8, travelers=2)
    state, _, thoughts = await run(req)
    stop = next(s for s in state["plan"].stops if "Konkan" in s.name)
    assert stop.name == "Konkan (Ratnagiri), Maharashtra"
    assert 22 <= stop.season.avg_min_c <= stop.season.avg_max_c <= 30
    assert seen["Ratnagiri"].state == "Maharashtra" and all(p.country_code == "IN" and p.state != "Azad Kashmir" for p in seen.values())
    assert any("Ratnagiri as the base for Konkan" in t["thought"] for t in thoughts if t["agent"] == "brain")
    assert "Konkan (Ratnagiri), Maharashtra" in [s.place for s in state["plan"].request.stops]  # later edits keep it


async def test_regions_pick_a_base_near_the_trip(maps):
    out = await places.resolve_trip(["Lalitpur", "Pune", "Mumbai", "Konkan"])
    assert out[3][0] == "Konkan (Ratnagiri), Maharashtra" and out[3][1].query == "Ratnagiri, Maharashtra"
    munnar = gc.region_place("Western Ghats", near=(9.97, 76.28), state="Kerala")
    assert munnar.title == "Western Ghats (Munnar)"
    assert gc.region_place("Spiti Valley").name == "Kaza" and gc.region_place("Pune") is None
    again = await geocode("Konkan (Ratnagiri), Maharashtra")  # what the request stores
    assert again == out[3][1]


async def test_an_unknown_name_never_lands_across_the_border(maps):
    with pytest.raises(ValueError):
        await geocode("Zzkot")


async def test_famous_far_away_stops_are_left_alone(maps):
    out = await places.resolve_trip(["Delhi", "Pune", "Mumbai", "Nashik", "Srinagar"])
    assert out[4][1].state == "Jammu and Kashmir"  # a long trip, not a mistake
    assert (await geocode("Udaipur")).state == "Rajasthan" and (await geocode("Aurangabad, Maharashtra")).name == "Aurangabad"


# ------------------------------------------------------------------ the critic repairs a wrong place

WRONG = Place("Dapoli", 34.1, 74.2, "Jammu and Kashmir", "IN")


def _mislaid(monkeypatch):
    real = places.resolve_trip

    async def resolve_trip(names, lookup=None):  # the first look-up got one stop wrong
        return [(n, WRONG if n == "Dapoli" else p) for n, p in await real(names, lookup)]
    monkeypatch.setattr(places, "resolve_trip", resolve_trip)


REQ = TripRequest(origin="Lalitpur", stops=[{"place": p} for p in ("Nashik", "Mumbai", "Dapoli")],
                  start_date=dt.date(2027, 1, 10), days=8, travelers=2)


async def test_critic_sends_a_wrong_state_stop_back_and_only_that_stop_is_researched_again(maps, models, monkeypatch):  # noqa: F811
    _mislaid(monkeypatch)
    where: list[str] = []

    async def stays_at(p, *a, **k):
        where.append(p.label)
        return []
    monkeypatch.setattr(G.planner.stays, "find_stays", stays_at)
    state, events, thoughts = await run(REQ)
    plan = state["plan"]
    got = next(s for s in plan.stops if s.name.startswith("Dapoli"))
    assert got.name == "Dapoli, Maharashtra" and haversine_km(got.lat, got.lon, 17.76, 73.19) < 1
    assert sorted(where) == sorted(["Nashik, Maharashtra", "Mumbai, Maharashtra", "Dapoli, Jammu and Kashmir", "Dapoli, Maharashtra"])
    geo_issue = next(i for i in plan.review.issues if i.kind == "geo")
    assert geo_issue.fixed and "Jammu and Kashmir" in geo_issue.message and plan.review.status == "revised"
    assert state["revision_count"] == 1 and not any("confirm this place" in w for w in plan.warnings)
    assert any("moved Dapoli to Maharashtra" in t["thought"] for t in thoughts)
    assert all("Kashmir" not in leg.from_name + leg.to_name for leg in plan.legs)
    assert [m for s, st, m in events if s == "destination" and st == "done"][-1].count("Maharashtra") == 3
    assert "Dapoli, Maharashtra" in [s.place for s in plan.request.stops]


async def test_a_place_that_stays_unconfirmed_is_said_plainly(maps, models, monkeypatch):  # noqa: F811
    _mislaid(monkeypatch)

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(places, "reresolve", nothing)
    state, _, _ = await run(REQ)
    assert "We couldn't confirm this place" in state["plan"].warnings[0]
    assert not next(i for i in state["plan"].review.issues if i.kind == "geo").fixed


# ------------------------------------------------------------------ gateway hubs

LALITPUR, PUNE = Place("Lalitpur", 24.69, 78.42, "Uttar Pradesh", "IN"), Place("Pune", 18.52, 73.86, "Maharashtra", "IN")


def _row(num, frm, to, dep, minutes, days=7):
    return {"num": num, "name": "Express", "classes": "SL,3A", "from_code": frm, "to_code": to, "d1": 1, "dep": dep,
            "d2": 1 + (dep + minutes) // 1440, "arr": (dep + minutes) % 1440, "duration_min": minutes, "km": minutes * 0.9,
            "board_days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][:days]}


@pytest.fixture
def rails(monkeypatch):
    """A timetable by (from, to) station; roads at 45 km/h; places by name."""
    table: dict[tuple[str, str], list[dict]] = {}

    async def between(a, b, on=None):
        return [dict(t) for t in table.get((a, b), [])]

    async def road(a, b, month=None):
        km = haversine_km(a.lat, a.lon, b.lat, b.lon) * 1.3
        h = round(km / 45, 1)
        leg = lambda mode: {"mode": mode, "from_place": a.label, "to_place": b.label, "duration_min": round(h * 60),  # noqa: E731
                            "cost": {"low_inr": round(km * 2), "high_inr": round(km * 3)}}
        return {"distance_km": km, "drive_hours": h, "notes": "", "bus_options": [leg("bus")], "cab_options": [leg("cab")] * 3}

    async def where(name, *_):
        return {"lalitpur": LALITPUR, "pune": PUNE}[name.split(",")[0].lower()]
    monkeypatch.setattr(rail.railradar, "between", between)
    monkeypatch.setattr(geo, "road_route", road)
    monkeypatch.setattr(rail, "geocode", where)
    return table


async def test_lalitpur_to_pune_goes_via_bhopal_when_the_direct_train_is_slow(rails):
    rails[("LAR", "PUNE")] = [_row("11078", "LAR", "PUNE", 1210, 1190)]
    rails[("LAR", "BPL")] = [_row("12716", "LAR", "BPL", 1140, 157)]
    opts = await planner.transport_options("Lalitpur", LALITPUR, "Pune", PUNE, 2)
    via = next(o for o in opts if o.via)
    assert via.via == "Bhopal" and [x.mode.value for x in via.legs][:2] == ["train", "flight"]
    assert planner.total_minutes(via) < 1190 - 120
    assert "only direct train from Lalitpur to Pune takes about 20 h" in via.note and "2.5 h train to Bhopal, then fly to Pune" in via.note
    assert "(PNQ)" in via.legs[1].to_place  # Pune's own airport, not Mumbai's
    assert opts[0].label == "Cheapest" and not opts[0].via  # the direct train stays on offer


async def test_missing_direct_train_uses_a_fast_train_from_the_hub_both_ways(rails):
    rails[("LAR", "BPL")] = [_row("12716", "LAR", "BPL", 600, 157)]
    rails[("BPL", "PUNE")] = [_row("12780", "BPL", "PUNE", 900, 850)]
    out = await planner.transport_options("Lalitpur", LALITPUR, "Pune", PUNE, 2)
    train = next(o for o in out if o.via and not any(x.mode.value == "flight" for x in o.legs))
    assert train.via == "Bhopal" and "There's no direct train from Lalitpur to Pune" in train.note
    rails[("PUNE", "BPL")] = [_row("12779", "PUNE", "BPL", 600, 850)]
    rails[("BPL", "LAR")] = [_row("12715", "BPL", "LAR", 120, 150)]
    back = [o for o in await planner.transport_options("Pune", PUNE, "Lalitpur", LALITPUR, 2) if o.via]
    assert back and all(o.via == "Bhopal" for o in back) and any("train to Lalitpur" in o.note for o in back)


async def test_a_good_direct_train_needs_no_hub(rails):
    rails[("LAR", "PUNE")] = [_row("1", "LAR", "PUNE", 1080, 800)]
    assert not any(o.via for o in await planner.transport_options("Lalitpur", LALITPUR, "Pune", PUNE, 2))
    assert gateways.why_not_direct("A", "B", [800], [2]) == "Direct trains from A to B run only 2 days a week"
    assert gateways.why_not_direct("A", "B", [800], [7]) is None and gateways.nearest(PUNE, LALITPUR) == []


async def test_the_hub_is_told_in_the_thought_and_the_summary_digest(maps, models, monkeypatch):  # noqa: F811
    from backend.app.digest import plan_digest
    from backend.app.models import CostBand, Leg, Mode, RouteOption

    def o(label, minutes, pp, **kw):
        return RouteOption(label=label, legs=[Leg(mode=Mode.train, from_place="A", to_place="B", duration_min=minutes,
                                                  cost=CostBand(low_inr=pp, high_inr=pp))], **kw)
    note = "There's no direct train from Lalitpur to Pune — take a 2.5 h train to Bhopal, then a direct train to Pune."

    async def legs(*a, **k):
        return [o("Cheapest", 1500, 900), o("Via Bhopal", 1000, 1200, via="Bhopal", note=note)]
    monkeypatch.setattr(planner, "transport_options", legs)
    state, _, thoughts = await run(TripRequest(origin="Lalitpur", destination="Pune", start_date=dt.date(2027, 1, 10), days=4, travelers=2))
    leg = state["plan"].legs[0]
    assert leg.pick.via == "Bhopal" and leg.pick.note == note  # about the same price, half a day saved: the plan takes it
    assert any("Bhopal" in t["thought"] for t in thoughts if t["agent"] == "transit")
    assert f"VIA Bhopal: {note}" in plan_digest(state["plan"])


def test_summary_adds_the_hub_only_when_it_was_left_out():
    from backend.app.graph.agents.narrator import tell_gateway
    from backend.app.models import AiNotes, CostBand, Leg, Mode, RouteOption, TravelLeg, TripPlan

    ride = lambda m: [Leg(mode=Mode.bus, from_place="A", to_place="B", duration_min=m, cost=CostBand(low_inr=1, high_inr=1))]  # noqa: E731
    slow = RouteOption(label="Cheapest", legs=ride(1500))
    hub = RouteOption(label="Fastest", legs=ride(600), via="Bhopal", note="Take a train to Bhopal, then fly.")
    plan = TripPlan(request=TripRequest(origin="Lalitpur", destination="Pune"), destination="Pune",
                    legs=[TravelLeg(from_name="Lalitpur", to_name="Pune", options=[slow, hub])])
    assert tell_gateway(AiNotes(overview="A fine winter trip to Pune."), plan).overview.endswith("a faster way: Take a train to Bhopal, then fly.")
    plan.legs[0].chosen = 1
    assert "faster way" not in tell_gateway(AiNotes(overview="A fine winter trip to Pune."), plan).overview
    plan.legs[0].chosen, slow.legs = 0, ride(300)  # the route in the plan is already quicker than the hub
    assert tell_gateway(AiNotes(overview="A fine winter trip to Pune."), plan).overview == "A fine winter trip to Pune."
    slow.legs = ride(1500)
    for said in ("You go through Bhopal to save time.", "Yeh trip bahut badhiya hai, aur kharcha kam hai."):
        assert tell_gateway(AiNotes(overview=said), plan).overview == said


async def test_older_city_names_are_the_indian_cities(maps):
    for old, new in (("Mysore", "Mysuru"), ("Madras", "Chennai"), ("Bombay", "Mumbai"), ("Calcutta", "Kolkata"), ("Cochin", "Kochi")):
        p = await geocode(old)
        assert (p.name, p.country_code) == (new, "IN")
