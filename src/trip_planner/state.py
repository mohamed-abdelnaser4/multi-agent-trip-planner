"""Pydantic models for the single source of truth: ``TripState``."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Pace = Literal["relaxed", "balanced", "packed"]
WeatherPref = Literal["warm", "mild", "cool", "any"]
BudgetStatus = Literal["ok", "tight", "over"]


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Requirements(Model):
    origin: str | None = None
    destination_preference: str | None = None
    start_date: date | None = None
    month: str | None = None
    nights: int | None = None
    travelers: int | None = None
    total_budget_usd: float | None = None
    interests: list[str] = Field(default_factory=list)
    pace: Pace | None = None
    weather_pref: WeatherPref | None = None


class Destination(Model):
    id: str
    name: str
    country: str
    lat: float
    lon: float
    cost_tier: int
    size: str
    daily_food_transport_usd: float


class ClimateMonth(Model):
    month: int
    avg_high_c: float
    avg_low_c: float
    rainy_day_share: float


class Candidate(Model):
    destination_id: str
    name: str
    country: str
    cost_tier: int
    travel_month: int
    avg_high_c: float
    avg_low_c: float
    rainy_day_share: float
    weather_band: str
    flight_duration_min: int | None = None
    estimated_flight_usd: float | None = None
    fit_score: float = 0.0
    reasons: list[str] = Field(default_factory=list)


class FlightOption(Model):
    id: str
    origin: str
    destination: str
    travel_date: date
    price_usd: float
    duration_min: int
    stops: int
    fare_class: str
    available: bool = True
    note: str | None = None


class HotelOption(Model):
    id: str
    destination: str
    name: str
    stars: int
    rating: float
    area: str
    nightly_price_usd: float
    rooms_left: int
    rooms_needed: int
    nights: int
    total_price_usd: float
    available: bool = True
    note: str | None = None
    lat: float | None = None
    lon: float | None = None


class Activity(Model):
    id: str
    destination: str
    name: str
    category: str
    price_usd: float
    duration_min: int
    indoor: bool
    rating: float
    open_hour: int
    close_hour: int
    closed_weekday: int | None = None
    lat: float
    lon: float


class DayStop(Model):
    activity_id: str
    name: str
    category: str
    start_time: str
    end_time: str
    price_usd: float
    indoor: bool
    lat: float | None = None
    lon: float | None = None


class DayPlan(Model):
    day_index: int
    date: date
    stops: list[DayStop] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class BudgetBreakdown(Model):
    flights_usd: float = 0.0
    hotels_usd: float = 0.0
    activities_usd: float = 0.0
    food_transport_usd: float = 0.0
    contingency_usd: float = 0.0
    total_usd: float = 0.0


class BudgetResult(Model):
    currency: str = "USD"
    total_usd: float
    budget_usd: float
    remaining_usd: float
    status: BudgetStatus
    breakdown: BudgetBreakdown
    assumptions: list[str] = Field(default_factory=list)


class Conflict(Model):
    type: str
    message: str
    from_agent: str | None = None
    to_agent: str | None = None
    details: dict = Field(default_factory=dict)


class HandoffRecord(Model):
    turn: int
    from_agent: str
    to_agent: str
    reason: str
    last_tool: str | None = None


class UsageSummary(Model):
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_usd: float = 0.0
    turns: int = 0


class TraceEntry(Model):
    kind: Literal["tool_call", "tool_result", "handoff", "agent_note", "error"]
    agent: str | None = None
    tool: str | None = None
    summary: str | None = None
    args: dict = Field(default_factory=dict)
    ms: float | None = None
    error: str | None = None


class TripState(Model):
    requirements: Requirements = Field(default_factory=Requirements)
    candidates: list[Candidate] = Field(default_factory=list)
    destination: Destination | None = None
    flight: FlightOption | None = None
    hotel: HotelOption | None = None
    days: list[DayPlan] = Field(default_factory=list)
    selected_activity_ids: list[str] = Field(default_factory=list)
    budget: BudgetResult | None = None
    conflicts: list[Conflict] = Field(default_factory=list)
    handoff_log: list[HandoffRecord] = Field(default_factory=list)
    usage: UsageSummary = Field(default_factory=UsageSummary)
    trace: list[TraceEntry] = Field(default_factory=list)

    def reset_plan(self) -> None:
        """Clear plan artefacts while keeping user requirements."""
        self.candidates = []
        self.destination = None
        self.flight = None
        self.hotel = None
        self.days = []
        self.selected_activity_ids = []
        self.budget = None
        self.conflicts = []


class HandoffPath(Model):
    path: list[str] = Field(default_factory=list)
    turns: int = 0
