"""Rule-based trip planner — the interim "brain" behind the UI.

It calls the same code the MCP servers expose (in-process, for speed) and composes a TripPlan.
Phase 3 replaces this module with LangGraph agents that call the MCP servers and reason with an LLM;
the API and UI stay the same because both speak TripRequest -> progress events -> TripPlan.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

from backend.app.config import get_settings
from backend.app.models import (
    Activity, CostBand, DayPlan, GroupTrip, Insight, InsightType, Leg, MetroInfo, Mode, RouteOption,
    SeasonVerdict, Stay, StayKind, StopPlan, StopRequest, TravelLeg, TripPlan, TripRequest, WebFind,
)
from mcp_servers.common.geocode import Place, geocode, haversine_km
from mcp_servers.common.knowledge import load_yaml
from mcp_servers.geo import logic as geo
from mcp_servers.rail import server as rail
from mcp_servers.research import logic as research
from mcp_servers.stays import logic as stays
from mcp_servers.weather import logic as weather

# (step key, status: running|done|warn|error, message, label shown in the UI)
Emit = Callable[..., Awaitable[None]]
PER_DAY = {"relaxed": 2, "moderate": 3, "packed": 4}
CATEGORY_TO_INTEREST = {"water": "water", "trek": "trekking", "adventure": "adventure"}


# ---------------------------------------------------------------- suggestions

def suggest_destinations(month: int, interests: list[str], budget_per_person_day: int | None = None, top: int = 5) -> list[dict]:
    seasons = load_yaml("seasons.yaml")
    wanted = set(weather.canonical_interests(interests))
    out = []
    for d in load_yaml("destinations.yaml"):
        region = seasons["regions"].get(d["state"], seasons["defaults"])
        score = float(region["base"][month - 1])
        reasons = list(region.get("notes", {}).get(month, []))[:1]
        overlap = wanted & set(d["tags"])
        score += 1.5 * len(overlap)
        closed = [i for i in overlap if month in region.get("closed", {}).get(i, [])]
        score -= 2.5 * len(closed)
        if closed:
            reasons.append(f"{', '.join(closed)} usually closed this month")
        if budget_per_person_day and budget_per_person_day < 1500 and d["tier"] == 3:
            score -= 2
            reasons.append("pricey for this budget")
        if overlap:
            reasons.insert(0, f"good for {', '.join(sorted(overlap))}")
        out.append({"name": d["name"], "place": d.get("place", d["name"]), "state": d["state"],
                    "score": round(score, 1), "tags": d["tags"], "reasons": reasons})
    return sorted(out, key=lambda x: -x["score"])[:top]


# ---------------------------------------------------------------- transport

def _leg(d: dict) -> Leg:
    return Leg(**{k: v for k, v in d.items() if k in Leg.model_fields})


def _code(label: str) -> str | None:
    m = re.search(r"\(([A-Z]{2,5})\)\s*$", label)
    return m.group(1) if m else None


def group_cost(opt: RouteOption, travelers: int) -> CostBand:
    """Rail/bus/flight fares are per person; a cab is per car (4 seats)."""
    lo = hi = 0
    for leg in opt.legs:
        n = math.ceil(travelers / 4) if leg.mode is Mode.cab else travelers
        lo += leg.cost.low_inr * n
        hi += leg.cost.high_inr * n
    return CostBand(low_inr=lo, high_inr=hi)


def total_minutes(opt: RouteOption) -> int:
    return sum(l.duration_min or 0 for l in opt.legs)


async def _last_mile(station_code: str | None, dest: Place, reverse: bool = False) -> Leg | None:
    st = rail.src().get(station_code) if station_code else None
    if not st or st.lat is None or haversine_km(st.lat, st.lon, dest.lat, dest.lon) < 8:
        return None
    st_place = Place(st.name, st.lat, st.lon, st.state, "IN")
    a, b = (dest, st_place) if reverse else (st_place, dest)
    r = await geo.road_route(a, b)
    km = r["distance_km"]
    use_bus = km > 60 and r["bus_options"]
    leg = _leg(r["bus_options"][-1] if use_bus else r["cab_options"][1])
    leg.notes = (f"{'Bus' if use_bus else 'Cab'} {km:.0f} km, ~{r['drive_hours']} h"
                 + (" · hill road, keep buffer" if r["notes"] else ""))
    return leg


async def transport_options(origin: str, origin_p: Place, dest: str, dest_p: Place, travelers: int, reverse: bool = False) -> list[RouteOption]:
    """Candidate routes from `origin` to `dest`, labelled Cheapest / Fastest / Comfort."""
    candidates: list[RouteOption] = []

    rail_res = await rail.trains_between(origin, dest, limit=6)
    for t in rail_res["trains"][:4]:
        legs = [_leg(t)]
        if lm := await _last_mile(_code(t["to_place"]), dest_p):
            legs.append(lm)
        if fm := await _last_mile(_code(t["from_place"]), origin_p, reverse=True):
            legs.insert(0, fm)
        candidates.append(RouteOption(label="train", legs=legs))
    for v in rail_res.get("via_railheads", [])[:2]:
        t = v["trains"][0]
        legs = [_leg(t)]
        if lm := await _last_mile(_code(t["to_place"]), dest_p):
            legs.append(lm)
        candidates.append(RouteOption(label="train", legs=legs))

    road = await geo.road_route(origin_p, dest_p)
    if road["bus_options"] and road["distance_km"] < 1200:
        bus = _leg(road["bus_options"][-1])
        bus.notes = f"Overnight AC sleeper likely · {road['distance_km']:.0f} km"
        candidates.append(RouteOption(label="bus", legs=[bus]))
    if road["distance_km"] < 700:
        cab = _leg(road["cab_options"][1])
        cab.notes = f"Private sedan, door to door · {road['distance_km']:.0f} km, ~{road['drive_hours']} h"
        candidates.append(RouteOption(label="cab", legs=[cab]))

    if not candidates:
        return []
    picked: dict[str, RouteOption] = {}
    cheapest = min(candidates, key=lambda o: group_cost(o, travelers).mid)
    picked["Cheapest"] = cheapest
    fastest = min(candidates, key=total_minutes)
    if fastest is not cheapest:
        picked["Fastest"] = fastest
    comfort = next((o for o in candidates if o is not cheapest and o is not fastest
                    and (o.label == "cab" or any("2A" in (l.notes or "") or "3A" in (l.notes or "") for l in o.legs))), None)
    if comfort:
        picked["Comfort"] = comfort
    return [RouteOption(label=k, legs=v.legs, group_cost=group_cost(v, travelers)) for k, v in picked.items()]


# ---------------------------------------------------------------- plan

def _month(req: TripRequest) -> int:
    return (req.start_date or dt.date.today() + dt.timedelta(days=30)).month


def allocate_nights(stops: list[StopRequest], days: int | None) -> list[int]:
    """Nights per stop. Given nights are kept; the rest share the remaining nights (≥1 each)."""
    given = [s.nights for s in stops]
    if all(n is not None for n in given):
        return [int(n) for n in given]  # type: ignore[arg-type]
    total = (days - 1) if days else 2 * len(stops)
    free = [i for i, n in enumerate(given) if n is None]
    left = max(total - sum(n for n in given if n is not None), len(free))
    base, extra = divmod(left, len(free))
    out = [n if n is not None else 0 for n in given]
    for k, i in enumerate(free):
        out[i] = base + (1 if k < extra else 0)
    return out


def best_order(origin: Place, stops: list[Place]) -> list[int]:
    """Visiting order (indices) minimising straight-line distance of origin → stops → origin."""
    from itertools import permutations

    if len(stops) <= 1:
        return list(range(len(stops)))
    if len(stops) > 7:  # too many permutations: nearest-neighbour
        order, cur, left = [], origin, list(range(len(stops)))
        while left:
            nxt = min(left, key=lambda i: haversine_km(cur.lat, cur.lon, stops[i].lat, stops[i].lon))
            order.append(nxt)
            left.remove(nxt)
            cur = stops[nxt]
        return order

    def length(order: tuple[int, ...]) -> float:
        pts = [origin, *[stops[i] for i in order], origin]
        return sum(haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(pts, pts[1:]))

    return list(min(permutations(range(len(stops))), key=length))


def _mark_season(acts: list[Activity], state: str | None, month: int) -> None:
    region = load_yaml("seasons.yaml")["regions"].get(state or "", {})
    closed = region.get("closed", {})
    for a in acts:
        interest = CATEGORY_TO_INTEREST.get(a.category)
        if interest and month in closed.get(interest, []):
            a.season_ok = False
            a.season_note = f"{a.category} is usually closed or unsafe in this month"


def _pick_stay(all_stays: list[Stay], per_night_budget: float | None) -> Stay | None:
    if not all_stays:
        return None
    if per_night_budget is None:
        return next((s for s in all_stays if s.kind in (StayKind.homestay, StayKind.guest_house)), all_stays[0])
    affordable = [s for s in all_stays if s.price_per_night and s.price_per_night.mid <= per_night_budget]
    pool = affordable or sorted(all_stays, key=lambda s: s.price_per_night.mid if s.price_per_night else 0)
    return max(pool, key=lambda s: s.price_per_night.mid if s.price_per_night else 0) if affordable else pool[0]


def _stay_cost(stay: Stay | None, nights: int, travelers: int) -> CostBand:
    if not stay or not stay.price_per_night or nights <= 0:
        return CostBand(low_inr=0, high_inr=0)
    units = travelers if stay.kind is StayKind.hostel else math.ceil(travelers / 2)
    return CostBand(low_inr=stay.price_per_night.low_inr * nights * units, high_inr=stay.price_per_night.high_inr * nights * units)


def _cluster_days(acts: list[Activity], n_days: int, per_day: int) -> list[list[Activity]]:
    """Greedy nearest-neighbour grouping so each day's stops are close to each other.
    Treks/peaks far from town get a day of their own."""
    # Food places are listed under "Things to do", not scheduled as the day's sights.
    pool = [a for a in acts if a.season_ok and a.lat is not None and a.category != "food"]
    days: list[list[Activity]] = []
    big = [a for a in pool if a.category == "trek" and (a.distance_km or 0) > 8]
    for a in big[: max(0, n_days // 2)]:
        days.append([a])
        pool.remove(a)
    while pool and len(days) < n_days:
        seed = pool.pop(0)
        group = [seed]
        pool.sort(key=lambda x: haversine_km(seed.lat, seed.lon, x.lat, x.lon))
        while pool and len(group) < per_day:
            group.append(pool.pop(0))
        days.append(group)
    return days


def _prose(text: str, sentences: int = 2) -> str:
    """First sentences of a Wikivoyage section, skipping listing lines ("1 Clark's Restaurant, ☏ ...")."""
    lines = [ln.strip() for ln in text.splitlines()
             if ln.strip() and not re.match(r"^\d", ln.strip()) and "☏" not in ln and not ln.strip().startswith("=")
             and not re.search(r"\d{1,2}(:\d\d)?\s?(AM|PM)", ln)]  # opening hours ⇒ a listing
    parts = re.split(r"(?<=[.!?])\s+", " ".join(lines))
    return " ".join(parts[:sentences])[:320]


def guide_tips(guide: dict | None) -> list[Insight]:
    out: list[Insight] = []
    if not guide:
        return out
    for section, itype in (("Stay safe", InsightType.warning), ("Eat", InsightType.food), ("Get around", InsightType.tip)):
        text = guide["sections"].get(section)
        if text and (prose := _prose(text)):
            out.append(Insight(type=itype, place=guide["title"], text=prose, source_url=guide["url"], source="wikivoyage"))
    return out


def _add(a: CostBand, b: CostBand) -> CostBand:
    return CostBand(low_inr=a.low_inr + b.low_inr, high_inr=a.high_inr + b.high_inr)


ZERO = CostBand(low_inr=0, high_inr=0)


def _leg_text(o: RouteOption | None, fallback: str) -> list[str]:
    if not o:
        return [fallback]
    return [f"{l.mode.value.title()}: {l.from_place} → {l.to_place}"
            + (f", dep {l.depart}" if l.depart else "")
            + (f" ({l.operator})" if l.operator and l.mode is Mode.train else "") for l in o.legs]


def compose(req: TripRequest, stops: list[StopPlan], legs: list[TravelLeg], group_trips: list[GroupTrip] | None = None,
            origin_metro: MetroInfo | None = None) -> TripPlan:
    """Budget, stay choice per stop, and a day-by-day plan across all stops."""
    travelers = req.travelers
    total_nights = sum(s.nights for s in stops)
    n_days = total_nights + 1

    transport = ZERO
    for leg in legs:
        if leg.options:
            transport = _add(transport, group_cost(leg.options[0], travelers))

    food_tier = "budget"
    if req.budget_inr:
        per_pp_day = req.budget_inr / travelers / n_days
        food_tier = "premium" if per_pp_day > 6000 else "moderate" if per_pp_day > 2500 else "budget"
    f_lo, f_hi = load_yaml("fares.yaml")["food_per_person_per_day"][food_tier]
    food = CostBand(low_inr=f_lo * n_days * travelers, high_inr=f_hi * n_days * travelers)
    local = CostBand(low_inr=300 * n_days * travelers, high_inr=800 * n_days * travelers)

    per_night_budget = None
    if req.budget_inr and total_nights:
        left = req.budget_inr - transport.mid - food.mid - local.mid
        per_night_budget = max(left, 0) / total_nights / max(1, math.ceil(travelers / 2))
    stay_total = ZERO
    for st in stops:
        pick = _pick_stay(st.stays, per_night_budget)
        st.stay_pick = pick.name if pick else None
        stay_total = _add(stay_total, _stay_cost(pick, st.nights, travelers))
    total = _add(_add(transport, food), _add(local, stay_total))

    warnings: list[str] = []
    for st in stops:
        if st.season and st.season.label in ("Avoid", "Mixed"):
            warnings.append(f"{st.name.split(',')[0]}: season is {st.season.label} ({st.season.score}/10) — "
                            + "; ".join(st.season.reasons[:2]))
    if req.budget_inr:
        if total.low_inr > req.budget_inr:
            warnings.append(f"Over budget: even the lowest estimate (₹{total.low_inr:,}) exceeds ₹{req.budget_inr:,}. "
                            "Try fewer days or stops, hostels, or closer places.")
        elif total.mid > req.budget_inr:
            warnings.append(f"Tight budget: typical cost ₹{total.mid:,} vs your ₹{req.budget_inr:,}. Stick to the cheapest options.")
    for leg in legs:
        if not leg.options:
            warnings.append(f"No train/bus route found automatically for {leg.from_name.split(',')[0]} → "
                            f"{leg.to_name.split(',')[0]} — check flights or nearby hubs.")
    for st in stops:
        closed = [a.name for a in st.activities if not a.season_ok]
        if closed:
            warnings.append(f"Likely closed this season near {st.name.split(',')[0]}: {', '.join(closed[:4])}")

    # ---- day by day
    per_day = PER_DAY.get(req.pace.value, 3)
    daily_food = food.mid // max(n_days, 1)
    daily_local = local.mid // max(n_days, 1)
    nightly = stay_total.mid // max(total_nights, 1)
    start = req.start_date
    days: list[DayPlan] = []

    def date_for(i: int) -> dt.date | None:
        return start + dt.timedelta(days=i) if start else None

    day_idx = 0
    for si, st in enumerate(stops):
        st.arrive = date_for(day_idx)
        leg = legs[si] if si < len(legs) else None
        opt = leg.options[0] if leg and leg.options else None
        short = st.name.split(",")[0]
        full_days = max(st.nights - 1, 0)
        groups = _cluster_days(st.activities, max(full_days, 1), per_day)
        evening = groups.pop(0) if full_days == 0 and groups else []
        leg_cost = group_cost(opt, travelers).mid if opt else 0
        items = (["Check out"] if si > 0 else []) + _leg_text(opt, f"Travel to {short}") + [f"Check in: {st.stay_pick or 'your stay'}"]
        items += [f"Evening: {a.name}" for a in evening[:2]]
        days.append(DayPlan(day=day_idx + 1, date=date_for(day_idx), title=f"Travel to {short}", items=items,
                            stay=st.stay_pick, est_cost_inr=leg_cost + daily_food + (nightly if st.nights else 0)))
        day_idx += 1
        for k in range(full_days):
            g = groups[k] if k < len(groups) else []
            if len(g) == 1 and g[0].category == "trek":
                title = f"Trek day: {g[0].name}"
                its = [f"Full day: {g[0].name} (~{g[0].distance_km} km away in a straight line — trailhead may be a drive) "
                       "· start early, carry water & rain gear"]
            elif g:
                title = " · ".join(a.name for a in g[:2])
                its = [f"{a.name} ({a.category}, {a.distance_km} km)" for a in g]
            else:
                title, its = f"Free day in {short}", ["Explore markets, cafés and local food at your pace"]
            days.append(DayPlan(day=day_idx + 1, date=date_for(day_idx), title=title, items=its, stay=st.stay_pick,
                                est_cost_inr=daily_food + daily_local + nightly))
            day_idx += 1
    home = legs[-1].options[0] if legs and legs[-1].options else None
    days.append(DayPlan(day=day_idx + 1, date=date_for(day_idx), title="Head home",
                        items=["Check out"] + _leg_text(home, "Travel home"),
                        est_cost_inr=(group_cost(home, travelers).mid if home else 0) + daily_food))

    first = stops[0] if stops else None
    breakdown = {"Transport": transport, "Stay": stay_total, "Food": food, "Local travel & tickets": local}
    return TripPlan(
        request=req, destination=" → ".join(s.name.split(",")[0] for s in stops) if len(stops) > 1 else (first.name if first else ""),
        season=first.season if first else None,
        outbound=legs[0].options if legs else [], inbound=legs[-1].options if legs else [],
        activities=[a for s in stops for a in s.activities], stays=[x for s in stops for x in s.stays],
        insights=[i for s in stops for i in s.insights], days=days, total_cost=total, cost_breakdown=breakdown,
        warnings=warnings, stops=stops, legs=legs, group_trips=group_trips or [], origin_metro=origin_metro,
    )


async def plan_trip(req: TripRequest, emit: Emit) -> tuple[TripPlan, dict[str, Any]]:
    """Plan a (multi-stop) trip. Emits progress per step; one failing source never sinks the plan."""
    settings = get_settings()
    month = _month(req)
    stop_reqs = req.stop_list()

    await emit("destination", "running", "Choosing destination", "Choosing destination")
    if not stop_reqs:
        per_pp = req.budget_inr // req.travelers // (req.days or 3) if req.budget_inr else None
        top = suggest_destinations(month, req.interests, per_pp, top=1)[0]
        stop_reqs = [StopRequest(place=f"{top['place']}, {top['state']}")]
        suggestion = f"Suggested {top['name']} — {'; '.join(top['reasons'][:2])}"
    else:
        suggestion = None
    nights = allocate_nights(stop_reqs, req.days)
    origin_p, *stop_ps = await asyncio.gather(geocode(req.origin), *(geocode(s.place) for s in stop_reqs))
    await emit("destination", "done", suggestion or (f"{origin_p.label} → " + " → ".join(p.label for p in stop_ps)
                                                       + f" · {sum(nights)} nights"), "Choosing destination")

    async def step(key: str, label: str, coro, summarize):
        await emit(key, "running", label, label)
        try:
            result = await coro
            await emit(key, "done", summarize(result), label)
            return result
        except Exception as e:  # one failing source must not sink the plan
            await emit(key, "error", f"Couldn't finish: {e}"[:200], label)
            return None

    def fmt_routes(opts):
        if not opts:
            return "No route found"
        return " · ".join(f"{o.label}: {'+'.join(l.mode.value for l in o.legs)}" for o in opts)

    async def season_task(p: Place):
        try:
            normals = await weather.month_normals(p, month)
        except Exception:
            normals = None
        return weather.score_season(p, month, normals, req.interests)

    hills = ("Himachal", "Uttarakhand", "Ladakh", "Sikkim", "Kashmir", "Meghalaya")

    async def acts_task(p: Place):
        radius = 35 if any(h in (p.state or "") for h in hills) else 20
        acts = await geo.nearby_attractions(p, radius, req.interests, limit=40, per_interest=10)
        _mark_season(acts, p.state, month)
        return acts

    budget_pp = req.budget_inr // req.travelers if req.budget_inr else None
    chain = [(req.origin, origin_p), *[(s.place, p) for s, p in zip(stop_reqs, stop_ps)], (req.origin, origin_p)]
    multi = len(stop_ps) > 1

    jobs: dict[str, Any] = {}
    for i in range(len(chain) - 1):
        (an, ap), (bn, bp) = chain[i], chain[i + 1]
        label = (f"Routes {ap.name} → {bp.name}" if multi else ("Finding routes there" if i == 0 else "Finding routes back"))
        jobs[f"leg{i}"] = step(f"leg{i}", label, transport_options(an, ap, bn, bp, req.travelers), fmt_routes)
    for i, p in enumerate(stop_ps):
        sfx = f" · {p.name}" if multi else ""
        jobs[f"season{i}"] = step(f"season{i}", "Season & weather" + sfx, season_task(p),
                                  lambda v: f"{v.label} ({v.score}/10)" + (f" — {v.reasons[0]}" if v.reasons else ""))
        jobs[f"acts{i}"] = step(f"acts{i}", "Places & activities" + sfx, acts_task(p),
                                lambda a: f"{len(a)} places: " + ", ".join(
                                    f"{n} {c}" for c, n in sorted(Counter(x.category for x in a).items(), key=lambda t: -t[1])))
        jobs[f"web{i}"] = step(f"web{i}", "Web search per interest" + sfx, research.activity_web(p.name, req.interests or ["sightseeing"]),
                               lambda w: f"{len(w)} guides & operators")
        jobs[f"stays{i}"] = step(f"stays{i}", "Places to stay" + sfx, stays.find_stays(p, 5, None, False, 12),
                                 lambda s: f"{len(s)} stays: " + ", ".join(sorted({x.kind.value.replace('_', ' ') for x in s})))
        jobs[f"guide{i}"] = step(f"guide{i}", "Travel guide" + sfx, geo.destination_guide(p.name), lambda g: f"Wikivoyage: {g['title']}")
        jobs[f"metro{i}"] = step(f"metro{i}", "Metro check" + sfx, geo.metro_info(p), _metro_msg)
        if i < settings.social_max_stops:
            jobs[f"social{i}"] = step(f"social{i}", "Reddit, Instagram & X" + sfx, research.social_insights(p.label),
                                      lambda r: " · ".join(f"{len(v)} {k}" for k, v in r.items()))
    jobs["metro_origin"] = step("metro_origin", f"Metro check · {origin_p.name}", geo.metro_info(origin_p), _metro_msg)
    # Use the user's own words ("Goa", not the geocoded "Panjim") — that's what operators name their trips.
    by_nights = sorted(range(len(stop_reqs)), key=lambda i: -nights[i])[:2]
    jobs["groups"] = step("groups", "Group trips you can join", _group_trips(
        [stop_reqs[i].place.split(",")[0].strip() for i in by_nights], origin_p.name, month, budget_pp),
        lambda g: f"{len(g)} group trips" + (f", {sum(1 for t in g if t.fits_budget)} within budget" if budget_pp else ""))

    await emit("__meta__", "running", str(len(jobs) + 2), "meta")  # total steps (+destination, +budget)
    results = dict(zip(jobs, await asyncio.gather(*jobs.values())))

    await emit("budget", "running", "Building itinerary & budget", "Building itinerary & budget")
    stop_plans: list[StopPlan] = []
    for i, p in enumerate(stop_ps):
        season = results.get(f"season{i}")
        st_list = results.get(f"stays{i}") or []
        if season and season.score >= 9:  # peak season → stays cost more
            m = load_yaml("fares.yaml")["stay_per_night"]["peak_multiplier"]
            for s in st_list:
                if s.price_per_night:
                    s.price_per_night = CostBand(low_inr=round(s.price_per_night.low_inr * m, -1),
                                                 high_inr=round(s.price_per_night.high_inr * m, -1))
        social = results.get(f"social{i}") or {}
        guide = results.get(f"guide{i}")
        arrive_idx = sum(nights[:i])
        links = {}
        if req.start_date and nights[i]:
            ci = req.start_date + dt.timedelta(days=arrive_idx)
            links = stays.booking_links(p.name, ci, ci + dt.timedelta(days=nights[i]), min(req.travelers, 16))
        stop_plans.append(StopPlan(
            name=p.label, lat=p.lat, lon=p.lon, nights=nights[i], season=season,
            activities=results.get(f"acts{i}") or [], stays=st_list,
            insights=guide_tips(guide) + [x for k in ("reddit", "instagram", "x") for x in social.get(k, [])],
            web_finds=results.get(f"web{i}") or [], metro=results.get(f"metro{i}"),
            guide_url=guide["url"] if guide else None, booking_links=links,
        ))
    legs = [TravelLeg(from_name=chain[i][1].label, to_name=chain[i + 1][1].label,
                      date=(req.start_date + dt.timedelta(days=sum(nights[:i]))) if req.start_date else None,
                      options=results.get(f"leg{i}") or []) for i in range(len(chain) - 1)]
    plan = compose(req, stop_plans, legs, results.get("groups") or [], results.get("metro_origin"))
    await emit("budget", "done", f"Estimated ₹{plan.total_cost.low_inr:,}–{plan.total_cost.high_inr:,} for {req.travelers}",
               "Building itinerary & budget")

    extras = {"origin": {"name": origin_p.label, "lat": origin_p.lat, "lon": origin_p.lon},
              "dest": {"name": stop_ps[0].label, "lat": stop_ps[0].lat, "lon": stop_ps[0].lon},
              "credits_remaining": research._credits["remaining"]}
    if stop_plans and stop_plans[0].booking_links:
        extras["booking_links"] = stop_plans[0].booking_links
    if g := results.get("guide0"):
        extras["guide"] = g
    return plan, extras


async def _group_trips(places: list[str], origin: str, month: int, budget_pp: int | None) -> list[GroupTrip]:
    batches = await asyncio.gather(*(research.group_trips(p, origin, month, budget_pp) for p in places))
    seen, out = set(), []
    for t in (t for b in batches for t in b):
        if t.operator not in seen:
            seen.add(t.operator)
            out.append(t)
    out.sort(key=lambda t: (t.fits_budget is not True, t.price_from_inr is None, t.price_from_inr or 0))
    return out[:10]


def _metro_msg(m: MetroInfo) -> str:
    if not m.has_metro:
        return f"No metro in {m.city}"
    return f"{m.city}: {', '.join(m.systems) or 'metro'}" + (f" · {len(m.lines)} lines" if m.lines else "")
