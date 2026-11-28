"""Logistics tools: flights, hotels and selection."""

from __future__ import annotations

from datetime import date
from typing import Any

from trip_planner.state import Conflict, FlightOption, HotelOption
from trip_planner.tools.base import ToolBox
from trip_planner.tools.util import destination_id, resolve_start_date


class LogisticsTools(ToolBox):
    async def search_flights(
        self,
        origin: str | None = None,
        destination: str | None = None,
        travel_date: str | None = None,
    ) -> dict[str, Any]:
        """Search flights for the trip and return fare options with availability.

        Args:
            origin: Origin hub id or name; defaults to requirements.
            destination: Destination id or name; defaults to the selected destination.
            travel_date: Outbound date as YYYY-MM-DD; defaults to the trip start.
        """

        async def operation() -> dict[str, Any]:
            requirements = self.state.requirements
            origin_id_value = origin or requirements.origin
            if not origin_id_value:
                return {"error": "Origin is required before searching flights."}
            destination_value = destination or (
                self.state.destination.id if self.state.destination else None
            )
            if not destination_value:
                return {"error": "Select a destination before searching flights."}
            destination_value = destination_id(self.providers.world, destination_value)
            if destination_value is None:
                return {"error": "Unknown destination."}
            if travel_date:
                try:
                    departure = date.fromisoformat(travel_date)
                except ValueError:
                    return {"error": "travel_date must be YYYY-MM-DD."}
            else:
                departure = resolve_start_date(requirements)
            if departure is None:
                return {"error": "A start date or month is required before searching flights."}

            origin_value = origin_id_value
            if origin_value not in self.providers.world.origins:
                for oid, row in self.providers.world.origins.items():
                    if row["name"].lower() == str(origin_value).lower():
                        origin_value = oid
                        break
            if origin_value not in self.providers.world.origins:
                return {"error": f"Unknown origin: {origin_value}."}

            options = await self.providers.flights.search_flights(
                str(origin_value), destination_value, departure
            )
            for option in options:
                self.session.flight_cache[option.id] = option
            available = [item for item in options if item.available]
            if not available:
                message = (
                    f"No flights are available from {origin_value} to {destination_value} "
                    f"on {departure.isoformat()}."
                )
                self.state.conflicts.append(
                    Conflict(
                        type="flight_unavailable",
                        message=message,
                        from_agent="Logistics",
                        to_agent="Concierge",
                    )
                )
                return {
                    "origin": origin_value,
                    "destination": destination_value,
                    "travel_date": departure.isoformat(),
                    "flights": [item.model_dump(mode="json") for item in options],
                    "total_found": len(options),
                    "available": False,
                    "next_step": "Hand off to Concierge so the user can change dates.",
                }
            return {
                "origin": origin_value,
                "destination": destination_value,
                "travel_date": departure.isoformat(),
                "flights": [item.model_dump(mode="json") for item in available[:5]],
                "total_found": len(available),
                "available": True,
                "next_step": "Call select_flight with one flight id.",
            }

        return await self._run(
            "search_flights",
            {"origin": origin, "destination": destination, "travel_date": travel_date},
            operation,
        )

    async def search_hotels(
        self,
        destination: str | None = None,
        check_in: str | None = None,
        nights: int | None = None,
        travelers: int | None = None,
    ) -> dict[str, Any]:
        """Search hotels for the stay and return nightly prices and availability.

        Args:
            destination: Destination id or name; defaults to the selected destination.
            check_in: Check-in date as YYYY-MM-DD; defaults to the trip start.
            nights: Number of nights; defaults to requirements.
            travelers: Number of travelers; defaults to requirements.
        """

        async def operation() -> dict[str, Any]:
            requirements = self.state.requirements
            destination_value = destination or (
                self.state.destination.id if self.state.destination else None
            )
            if not destination_value:
                return {"error": "Select a destination before searching hotels."}
            destination_value = destination_id(self.providers.world, destination_value)
            if destination_value is None:
                return {"error": "Unknown destination."}
            if check_in:
                try:
                    arrival = date.fromisoformat(check_in)
                except ValueError:
                    return {"error": "check_in must be YYYY-MM-DD."}
            else:
                arrival = resolve_start_date(requirements)
            if arrival is None:
                return {"error": "A start date or month is required before searching hotels."}
            stay_nights = nights or requirements.nights
            guest_count = travelers or requirements.travelers
            if not stay_nights or not guest_count:
                return {"error": "Nights and travelers are required before searching hotels."}

            options = await self.providers.hotels.search_hotels(
                destination_value, arrival, stay_nights, guest_count
            )
            for option in options:
                self.session.hotel_cache[option.id] = option
            available = [item for item in options if item.available]
            sold_out = [item for item in options if not item.available]
            if not available:
                message = (
                    f"Every hotel in {destination_value} is sold out for "
                    f"{arrival.isoformat()} for {stay_nights} night(s)."
                )
                self.state.conflicts.append(
                    Conflict(
                        type="hotel_sold_out",
                        message=message,
                        from_agent="Logistics",
                        to_agent="Concierge",
                    )
                )
                return {
                    "destination": destination_value,
                    "check_in": arrival.isoformat(),
                    "nights": stay_nights,
                    "hotels": [item.model_dump(mode="json") for item in options[:8]],
                    "available": False,
                    "sold_out_count": len(sold_out),
                    "next_step": "Hand off to Concierge so the user can change dates.",
                }
            return {
                "destination": destination_value,
                "check_in": arrival.isoformat(),
                "nights": stay_nights,
                "hotels": [item.model_dump(mode="json") for item in available[:8]],
                "available": True,
                "total_found": len(available),
                "sold_out_count": len(sold_out),
                "next_step": "Call select_hotel with one hotel id.",
            }

        return await self._run(
            "search_hotels",
            {
                "destination": destination,
                "check_in": check_in,
                "nights": nights,
                "travelers": travelers,
            },
            operation,
        )

    async def select_flight(self, flight_id: str) -> dict[str, Any]:
        """Select a flight returned by search_flights.

        Args:
            flight_id: The exact id from a previous flight result.
        """

        async def operation() -> dict[str, Any]:
            option = self.session.flight_cache.get(flight_id)
            if not isinstance(option, FlightOption):
                return {"error": "Unknown flight id. Call search_flights first."}
            if not option.available:
                return {"error": "That flight is not available on these dates."}
            self.state.flight = option
            return {
                "flight": option.model_dump(mode="json"),
                "next_step": "Select a hotel, then hand off to Budget.",
            }

        return await self._run("select_flight", {"flight_id": flight_id}, operation)

    async def select_hotel(self, hotel_id: str) -> dict[str, Any]:
        """Select a hotel returned by search_hotels.

        Args:
            hotel_id: The exact id from a previous hotel result.
        """

        async def operation() -> dict[str, Any]:
            option = self.session.hotel_cache.get(hotel_id)
            if not isinstance(option, HotelOption):
                return {"error": "Unknown hotel id. Call search_hotels first."}
            if not option.available:
                return {"error": "That hotel is sold out for these dates."}
            self.state.hotel = option
            return {
                "hotel": option.model_dump(mode="json"),
                "next_step": "Hand off to Budget for a total and status.",
            }

        return await self._run("select_hotel", {"hotel_id": hotel_id}, operation)
