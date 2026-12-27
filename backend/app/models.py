"""Shared data contracts for agents, MCP servers, the API and the fine-tuning dataset.

Keep these stable: the fine-tuned extractor is trained to emit TripRequest and Insight JSON.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field, model_validator

from . import money, timeline
from .regions import Region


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


class RoutePref(BaseModel):
    """How the traveller asked to travel ("fly back", "cab everywhere"): beats the agents' own pick."""

    leg: Literal["all", "outbound", "return"] = "all"
    mode: Mode | None = None   # the whole journey, or its first part when it goes `via` somewhere
    via: str | None = Field(None, max_length=80)  # "train to Delhi, then a cab": change in Delhi
    then: Mode | None = None   # how to go on from `via`


class TripBrief(BaseModel):
    """What the traveller asked for, as hard limits: read from their words by the Intake agent, shown to them to check,
    then kept with the trip. Anything they didn't say stays empty; nothing here is a guess."""

    region: Region | None = None       # "North East" + its states; None = they named no area
    named_places: list[str] = Field(default_factory=list, max_length=8)  # towns they named: go to exactly these
    days_min: int | None = Field(None, ge=1, le=60)  # "8-10 days" stays a range
    days_max: int | None = Field(None, ge=1, le=60)
    month: int | None = Field(None, ge=1, le=12)  # "in January", when they named no day; start_date may still hold a guessed 1st
    people: int | None = Field(None, ge=1, le=50)
    who: str = Field("", max_length=80)               # "3 friends", "parents and a toddler"
    must_haves: list[str] = Field(default_factory=list, max_length=8)
    avoid: list[str] = Field(default_factory=list, max_length=8)
    said: dict[str, str] = Field(default_factory=dict)  # for each limit, the traveller's own words it came from
    open: bool = True                  # no towns named: the route is ours to suggest

    @model_validator(mode="after")
    def _range(self) -> TripBrief:
        if self.days_min and self.days_max and self.days_min > self.days_max:
            self.days_min, self.days_max = self.days_max, self.days_min
        return self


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
    description: str | None = Field(None, max_length=2000, description="The user's own words, if they described the trip")
    # Cross-trip preferences kept in the browser (home city, pace, budget style, transit likes, dislikes)
    traveler_dna: dict[str, Any] | None = Field(None, description="Traveller's saved preferences, if any")
    route_prefs: list[RoutePref] = Field(default_factory=list, max_length=6, description="Transport the user asked for")
    brief: TripBrief | None = Field(None, description="What the traveller asked for, once they have checked it")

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
    through: list[tuple[float, float]] | None = None  # lon, lat of towns a drive is sent through to avoid a shut pass


class RouteOption(BaseModel):
    label: str  # "Cheapest", "Fastest", "Comfort"
    legs: list[Leg]
    group_cost: CostBand | None = None  # whole group: per-person fares × travellers, cabs per car
    via: str | None = None  # gateway city this route changes at, when the direct train is poor ("Bhopal")
    note: str | None = None  # the Transit agent's trade-off note ("overnight train saves Day 1")

    @computed_field
    @property
    def duration_min(self) -> int:
        """Door to door, waits included."""
        return timeline.door_to_door(self.legs)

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
    open_months: list[int] | None = None    # months it is known to run well; None = unknown
    closed_months: list[int] | None = None  # months it is known not to run
    altitude_m: int | None = None
    difficulty: str | None = None  # easy | moderate | hard
    source_url: str | None = None


class Stay(BaseModel):
    name: str
    kind: StayKind
    lat: float | None = None
    lon: float | None = None
    price_per_night: CostBand | None = None
    booking_url: str | None = None
    source: str = "osm"
    note: str | None = None  # the Stays agent's one-line reason ("quiet riverside stay, away from Mall Road")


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
    left_out: list[str] = Field(default_factory=list)  # activities unsafe or closed on these dates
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
    closed_pass: str | None = None  # with no options: the pass, shut on these dates, that the road needs
    chosen: int = 0  # the option the plan uses (the Brain or the Critic may pick other than Cheapest)
    # Worked out from the chosen option: trip day (0 = first day) and clock time it leaves and arrives.
    depart_day: int | None = None
    depart_time: str | None = None
    arrive_day: int | None = None
    arrive_time: str | None = None

    @property
    def pick(self) -> RouteOption | None:
        """The option the plan uses: `chosen` when valid, else the first (Cheapest)."""
        if not self.options:
            return None
        return self.options[self.chosen] if 0 <= self.chosen < len(self.options) else self.options[0]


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
    # LLM layer
    ai: AiNotes | None = None
    parent: str | None = None  # slug of the plan this one was refined from
    review: PlanReview | None = None  # the Reality Critic's audit
    ideas: list[TripIdea] = Field(default_factory=list)  # what to try when it doesn't fit the budget or the dates

    @computed_field
    @property
    def total_inr(self) -> int | None:
        """The one rounded typical total shown everywhere."""
        c = self.total_cost
        return money.rounded(c.low_inr, c.high_inr) if c else None

    @computed_field
    @property
    def over_budget_inr(self) -> int | None:
        """How far over the limit (0 = within it); None without a budget."""
        if self.total_inr is None or not self.request.budget_inr:
            return None
        return max(self.total_inr - self.request.budget_inr, 0)


# ---------------------------------------------------------------- LLM contracts

class ReviewIssue(BaseModel):
    kind: str          # budget | fatigue | season | geo | stay | closed | time | dates
    severity: str      # critical | warning
    message: str
    fixed: bool = False


class TripIdea(BaseModel):
    """One way to make a trip fit, worked out in code (see ideas.py)."""

    kind: str  # cheaper | shorter | longer | later | closer | budget | route
    text: str
    ask: str | None = None  # the chat message that makes this change; None = nothing the chat can do for them


class PlanReview(BaseModel):
    """What the Reality Critic checked and what the one revision changed."""

    status: str = "approved"  # approved | revised | blocked
    issues: list[ReviewIssue] = Field(default_factory=list)
    summary: str = ""


class DayNote(BaseModel):
    day: int
    note: str


class Tip(BaseModel):
    text: str
    source_url: str | None = None


class AiNotes(BaseModel):
    """What the Narrator writes on top of the computed plan. Grounded in the plan digest only."""

    overview: str = ""
    day_notes: list[DayNote] = Field(default_factory=list)
    top_tips: list[Tip] = Field(default_factory=list)
    watch_outs: list[str] = Field(default_factory=list)
    savings: list[str] = Field(default_factory=list)  # older trips only; newer ones have TripPlan.ideas
    language: str | None = None  # "en" | "hi" | "hinglish": the style the user wrote in


class TripRequestDraft(BaseModel):
    """A partly-filled TripRequest, as the Intake agent understands it so far."""

    origin: str | None = None
    stops: list[StopRequest] = Field(default_factory=list, max_length=8)
    start_date: dt.date | None = None
    return_date: dt.date | None = None
    days: int | None = Field(None, ge=1, le=60)
    budget_inr: int | None = Field(None, ge=0)
    travelers: int | None = Field(None, ge=1, le=50)
    interests: list[str] = Field(default_factory=list)
    pace: Pace | None = None

    def merged_into(self, base: dict) -> dict:
        """`base` (a TripRequest/draft dict) with every field this draft sets overriding it."""
        out = dict(base)
        for k, v in self.model_dump(mode="json", exclude_none=True).items():
            if isinstance(v, list) and not v and k in ("stops", "interests"):
                continue  # empty list = "not mentioned", not "clear it"
            out[k] = v
        return out


class IntakeQuestion(BaseModel):
    field: str  # origin | stops | start_date | days | budget_inr | travelers | interests | pace | place
    text: str
    options: list[str] = Field(default_factory=list)


class IntakeResult(BaseModel):
    request: TripRequestDraft = Field(default_factory=TripRequestDraft)
    brief: TripBrief = Field(default_factory=TripBrief)
    questions: list[IntakeQuestion] = Field(default_factory=list)
    reply: str = ""
    ready: bool = False  # all required fields known → the UI can plan it


class DayOverride(BaseModel):
    day: int
    title: str | None = None
    items: list[str] = Field(default_factory=list)


class RefinePatch(BaseModel):
    """A change the user asked for in chat: request edits (re-run tools) and/or day edits (no tools)."""

    summary: str  # one line, in the user's language: what will change
    request_changes: TripRequestDraft = Field(default_factory=TripRequestDraft)
    remove_stops: list[str] = Field(default_factory=list)
    route_prefs: list[RoutePref] = Field(default_factory=list)
    day_overrides: list[DayOverride] = Field(default_factory=list)
    clear: list[Literal["budget_inr"]] = Field(default_factory=list)  # settings to remove ("no budget limit")


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)
