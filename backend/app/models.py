"""Shared data contracts for agents, MCP servers, the API and the fine-tuning dataset.

Keep these stable: the fine-tuned extractor is trained to emit TripRequest and Insight JSON.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class Pace(StrEnum):
    relaxed = "relaxed"
    moderate = "moderate"
    packed = "packed"


class Mode(StrEnum):
    train = "train"
    flight = "flight"
    bus = "bus"
    cab = "cab"
    ferry = "ferry"
    walk = "walk"


class StayKind(StrEnum):
    hotel = "hotel"
    hostel = "hostel"
    guest_house = "guest_house"
    homestay = "homestay"
    apartment = "apartment"  # Airbnb-style
    camp = "camp"


class StopRequest(BaseModel):
    place: str = Field(min_length=2)
    nights: int | None = Field(None, ge=0, le=30, description="None = let the planner split the days")


class TripRequest(BaseModel):
    """What the Intake agent extracts from the user's free text."""

    origin: str = Field(description="Home city, e.g. 'Delhi'")
    destination: str | None = Field(None, description="Single destination (shorthand for one stop); None + no stops = suggest one")
    stops: list[StopRequest] = Field(default_factory=list, max_length=8, description="Multi-destination trip, in visiting order")
    start_date: dt.date | None = None
    return_date: dt.date | None = None
    days: int | None = Field(None, ge=1, le=60)
    budget_inr: int | None = Field(None, ge=0, description="Total budget for the group, INR")
    travelers: int = Field(1, ge=1, le=50)
    interests: list[str] = Field(default_factory=list, description="e.g. trekking, beaches, water sports")
    pace: Pace = Pace.moderate

    @model_validator(mode="after")
    def _fill_days(self) -> TripRequest:
        if self.start_date and self.return_date:
            if self.return_date < self.start_date:
                raise ValueError("return_date is before start_date")
            if self.days is None:
                self.days = (self.return_date - self.start_date).days + 1
        return self

    def stop_list(self) -> list[StopRequest]:
        if self.stops:
            return list(self.stops)
        return [StopRequest(place=self.destination)] if self.destination else []

    def missing_fields(self) -> list[str]:
        """Fields the Intake agent should ask a clarifying question about."""
        missing = []
        if not self.start_date:
            missing.append("start_date")
        if not self.days and not self.return_date:
            missing.append("days_or_return_date")
        if self.budget_inr is None:
            missing.append("budget_inr")
        return missing


class CostBand(BaseModel):
    low_inr: int
    high_inr: int

    @property
    def mid(self) -> int:
        return (self.low_inr + self.high_inr) // 2


class Leg(BaseModel):
    mode: Mode
    from_place: str
    to_place: str
    depart: str | None = None  # free-form "2027-07-03 21:40" — sources vary in precision
    duration_min: int | None = None
    cost: CostBand
    operator: str | None = None  # train number/name, airline, bus operator
    booking_url: str | None = None
    notes: str | None = None


class RouteOption(BaseModel):
    label: str  # "Cheapest", "Fastest", "Comfort"
    legs: list[Leg]
    group_cost: CostBand | None = None  # whole group: per-person fares × travellers, cabs per car

    @property
    def total_cost(self) -> CostBand:
        return CostBand(
            low_inr=sum(l.cost.low_inr for l in self.legs),
            high_inr=sum(l.cost.high_inr for l in self.legs),
        )


class Activity(BaseModel):
    name: str
    category: str  # trek, water, sightseeing, food, culture ...
    lat: float | None = None
    lon: float | None = None
    distance_km: float | None = None
    cost: CostBand | None = None
    season_ok: bool = True
    season_note: str | None = None
    source_url: str | None = None


class Stay(BaseModel):
    name: str
    kind: StayKind
    lat: float | None = None
    lon: float | None = None
    price_per_night: CostBand | None = None
    booking_url: str | None = None
    source: str = "osm"


class InsightType(StrEnum):
    tip = "tip"
    warning = "warning"
    scam = "scam"
    hidden_gem = "hidden_gem"
    food = "food"
    budget = "budget"


class Insight(BaseModel):
    """What the Local-Insights extractor pulls out of a Reddit/YouTube/web snippet."""

    type: InsightType
    place: str | None = None
    text: str
    season: str | None = None  # "monsoon", "winter", "Jul-Sep" ...
    sentiment: float = Field(0.0, ge=-1, le=1)
    source_url: str | None = None
    source: str | None = None       # instagram | x | reddit | wikivoyage | web
    author: str | None = None
    engagement: int | None = None   # likes / upvotes
    posted: str | None = None       # ISO date


class GroupTrip(BaseModel):
    """A scheduled group departure / community trip a solo traveller can join."""

    title: str
    operator: str
    url: str
    price_from_inr: int | None = None
    duration: str | None = None       # "4N/5D"
    departs_from: str | None = None
    schedule: str | None = None       # "Every Friday", "12 Nov, 19 Nov"
    fits_budget: bool | None = None
    snippet: str | None = None


class MetroInfo(BaseModel):
    city: str
    has_metro: bool
    systems: list[str] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    stations: int = 0
    note: str | None = None
    source: str = "osm"


class WebFind(BaseModel):
    """A web result for an interest (article, operator, listing) with a price if one was visible."""

    interest: str
    title: str
    url: str
    snippet: str | None = None
    price_from_inr: int | None = None


class SeasonVerdict(BaseModel):
    place: str
    month: int = Field(ge=1, le=12)
    score: int = Field(ge=0, le=10, description="10 = ideal time to go")
    label: str  # "Ideal", "Good", "Mixed", "Avoid"
    reasons: list[str] = Field(default_factory=list)
    avg_max_c: float | None = None
    avg_min_c: float | None = None
    avg_rain_mm: float | None = None


class DayPlan(BaseModel):
    day: int
    date: dt.date | None = None
    title: str
    items: list[str]
    stay: str | None = None
    est_cost_inr: int = 0


class StopPlan(BaseModel):
    name: str
    lat: float
    lon: float
    nights: int
    arrive: dt.date | None = None
    season: SeasonVerdict | None = None
    activities: list[Activity] = Field(default_factory=list)
    stays: list[Stay] = Field(default_factory=list)
    stay_pick: str | None = None
    insights: list[Insight] = Field(default_factory=list)
    web_finds: list[WebFind] = Field(default_factory=list)
    metro: MetroInfo | None = None
    guide_url: str | None = None
    booking_links: dict[str, str] = Field(default_factory=dict)


class TravelLeg(BaseModel):
    from_name: str
    to_name: str
    date: dt.date | None = None
    options: list[RouteOption] = Field(default_factory=list)


class TripPlan(BaseModel):
    request: TripRequest
    destination: str
    season: SeasonVerdict | None = None
    outbound: list[RouteOption] = Field(default_factory=list)
    inbound: list[RouteOption] = Field(default_factory=list)
    activities: list[Activity] = Field(default_factory=list)
    stays: list[Stay] = Field(default_factory=list)
    insights: list[Insight] = Field(default_factory=list)
    days: list[DayPlan] = Field(default_factory=list)
    total_cost: CostBand | None = None
    cost_breakdown: dict[str, CostBand] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    # multi-destination
    stops: list[StopPlan] = Field(default_factory=list)
    legs: list[TravelLeg] = Field(default_factory=list)
    group_trips: list[GroupTrip] = Field(default_factory=list)
    origin_metro: MetroInfo | None = None
