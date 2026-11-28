"""Mock provider implementations over the committed simulated dataset."""

from __future__ import annotations

import asyncio
import json
import random
from datetime import date
from pathlib import Path

from trip_planner.config import DATA_DIR, settings
from trip_planner.pricing import (
    build_flight_options,
    build_hotel_options,
    climate_for_month,
)
from trip_planner.providers.base import ProviderError
from trip_planner.state import Activity, ClimateMonth, FlightOption, HotelOption

SEED = "trip-planner-v1"


def _load(name: str) -> dict:
    path = Path(DATA_DIR) / name
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


class WorldData:
    """In-memory view of the generated dataset."""

    def __init__(self) -> None:
        destinations = _load("destinations.json")
        self.origins: dict[str, dict] = {item["id"]: item for item in destinations["origins"]}
        self.destinations: dict[str, dict] = {
            item["id"]: item for item in destinations["destinations"]
        }
        self.cost_tiers: dict[str, dict] = destinations["cost_tiers"]
        self.routes: list[dict] = _load("flights.json")["routes"]
        self.route_by_pair: dict[tuple[str, str], dict] = {
            (item["origin"], item["destination"]): item for item in self.routes
        }
        self.hotels: list[dict] = _load("hotels.json")["hotels"]
        self.hotels_by_destination: dict[str, list[dict]] = {}
        for hotel in self.hotels:
            self.hotels_by_destination.setdefault(hotel["destination"], []).append(hotel)
        self.activities: list[dict] = _load("activities.json")["activities"]
        self.activities_by_destination: dict[str, list[dict]] = {}
        for activity in self.activities:
            self.activities_by_destination.setdefault(activity["destination"], []).append(
                activity
            )
        self.climate: dict[str, list[dict]] = _load("climate.json")["climate"]
        self.events: list[dict] = _load("events.json")["events"]

    def activity(self, activity_id: str) -> Activity | None:
        for item in self.activities:
            if item["id"] == activity_id:
                return Activity(**item)
        return None


class _MockBase:
    provider_name = "mock"

    def __init__(self, world: WorldData, failure_rate: float | None = None) -> None:
        self.world = world
        self._failure_rate = failure_rate
        self._rng = random.Random(f"{SEED}:{self.provider_name}")
        self._requests = 0

    @property
    def failure_rate(self) -> float:
        return settings.mock_failure_rate if self._failure_rate is None else self._failure_rate

    async def _simulate(self) -> None:
        self._requests += 1
        if settings.mock_latency_ms > 0:
            await asyncio.sleep(settings.mock_latency_ms / 1000.0)
        if self.failure_rate > 0 and self._rng.random() < self.failure_rate:
            raise ProviderError(
                self.provider_name,
                f"The {self.provider_name} provider is temporarily unavailable.",
                retryable=True,
            )


class MockClimateProvider(_MockBase):
    provider_name = "climate"

    async def get_climate(self, destination_id: str) -> list[ClimateMonth]:
        await self._simulate()
        raw = self.world.climate.get(destination_id)
        if not raw:
            raise ProviderError(self.provider_name, "Unknown destination.", retryable=False)
        return [ClimateMonth(**item) for item in raw]


class MockFlightProvider(_MockBase):
    provider_name = "flights"

    async def search_flights(
        self, origin: str, destination: str, travel_date: date
    ) -> list[FlightOption]:
        await self._simulate()
        route = self.world.route_by_pair.get((origin, destination))
        if route is None:
            return []
        dest = self.world.destinations[destination]
        return build_flight_options(
            route,
            travel_date,
            float(dest["lat"]),
            self.world.origins[origin]["name"],
            dest["name"],
        )


class MockHotelProvider(_MockBase):
    provider_name = "hotels"

    async def search_hotels(
        self, destination: str, check_in: date, nights: int, travelers: int
    ) -> list[HotelOption]:
        await self._simulate()
        raw = self.world.hotels_by_destination.get(destination)
        if not raw:
            raise ProviderError(self.provider_name, "Unknown destination.", retryable=False)
        options = [
            build_hotel_options(hotel, check_in, nights, travelers, self.world.events)
            for hotel in raw
        ]
        options.sort(key=lambda item: (not item.available, item.total_price_usd))
        return options


class MockActivityProvider(_MockBase):
    provider_name = "activities"

    async def search_activities(
        self, destination: str, interests: list[str] | None = None
    ) -> list[Activity]:
        await self._simulate()
        raw = self.world.activities_by_destination.get(destination)
        if raw is None:
            raise ProviderError(self.provider_name, "Unknown destination.", retryable=False)
        items = [Activity(**item) for item in raw]
        if interests:
            wanted = {interest.lower() for interest in interests}
            items = [item for item in items if item.category.lower() in wanted]
        items.sort(key=lambda item: (-item.rating, item.price_usd))
        return items

    async def get_activity(self, activity_id: str) -> Activity | None:
        await self._simulate()
        return self.world.activity(activity_id)


class MockProviders:
    """Container that shares one loaded world across all providers."""

    def __init__(self, failure_rate: float | None = None) -> None:
        self.world = WorldData()
        self.climate = MockClimateProvider(self.world, failure_rate)
        self.flights = MockFlightProvider(self.world, failure_rate)
        self.hotels = MockHotelProvider(self.world, failure_rate)
        self.activities = MockActivityProvider(self.world, failure_rate)

    def climate_month(self, destination_id: str, month: int) -> ClimateMonth:
        raw = self.world.climate[destination_id]
        return climate_for_month([ClimateMonth(**item) for item in raw], month)
