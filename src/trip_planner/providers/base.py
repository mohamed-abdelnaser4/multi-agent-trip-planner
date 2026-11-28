"""Provider interfaces and error models.

The rest of the application depends only on these Protocols, never on the mock
implementations. A future real-API implementation could be dropped in behind
the same interfaces.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from trip_planner.state import Activity, ClimateMonth, FlightOption, HotelOption


class ProviderError(Exception):
    """Structured, user-reportable provider failure."""

    def __init__(self, provider: str, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.provider = provider
        self.message = message
        self.retryable = retryable

    def to_dict(self) -> dict:
        return {
            "error": self.message,
            "retryable": self.retryable,
            "provider": self.provider,
        }


@runtime_checkable
class ClimateProvider(Protocol):
    async def get_climate(self, destination_id: str) -> list[ClimateMonth]:
        """Return twelve monthly climate summaries for a destination."""
        ...


@runtime_checkable
class FlightProvider(Protocol):
    async def search_flights(
        self, origin: str, destination: str, travel_date: date
    ) -> list[FlightOption]:
        """Return fare options for an origin/destination/date. Empty means no route."""
        ...


@runtime_checkable
class HotelProvider(Protocol):
    async def search_hotels(
        self, destination: str, check_in: date, nights: int, travelers: int
    ) -> list[HotelOption]:
        """Return hotel options with availability for the stay."""
        ...


@runtime_checkable
class ActivityProvider(Protocol):
    async def search_activities(
        self, destination: str, interests: list[str] | None = None
    ) -> list[Activity]:
        """Return bookable activities, optionally filtered by interest category."""
        ...

    async def get_activity(self, activity_id: str) -> Activity | None:
        """Return a single activity by id, or None when it does not exist."""
        ...
