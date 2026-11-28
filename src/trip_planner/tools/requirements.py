"""Concierge tools: requirements capture and trip summary."""

from __future__ import annotations

from datetime import date
from typing import Any

from trip_planner.state import Requirements
from trip_planner.tools.base import ToolBox
from trip_planner.tools.util import MONTH_NAMES, destination_id, origin_id, parse_month

INTEREST_SYNONYMS = {
    "food": "food",
    "foodie": "food",
    "cuisine": "food",
    "history": "history",
    "historical": "history",
    "culture": "history",
    "nature": "nature",
    "beach": "nature",
    "ski": "nature",
    "skiing": "nature",
    "outdoors": "nature",
    "hiking": "nature",
    "trekking": "nature",
    "nightlife": "nightlife",
    "bars": "nightlife",
    "art": "art",
    "museums": "art",
    "museum": "art",
    "wellness": "wellness",
    "spa": "wellness",
    "family": "family",
    "kids": "family",
}

REQUIRED_FIELDS = [
    "origin",
    "start date or month",
    "nights",
    "travelers",
    "total budget in USD",
    "interests",
    "pace",
    "weather preference",
]


def normalize_interests(values: list[str] | None) -> list[str]:
    result: list[str] = []
    for value in values or []:
        key = value.strip().lower()
        mapped = INTEREST_SYNONYMS.get(key, key)
        if (
            mapped in {"food", "history", "nature", "nightlife", "art", "wellness", "family"}
            and mapped not in result
        ):
            result.append(mapped)
    return result


def missing_requirements(requirements: Requirements) -> list[str]:
    missing: list[str] = []
    if not requirements.origin:
        missing.append("origin")
    if not requirements.nights:
        missing.append("nights")
    if not requirements.travelers:
        missing.append("travelers")
    if not requirements.total_budget_usd:
        missing.append("total budget in USD")
    return missing


class RequirementsTools(ToolBox):
    async def update_requirements(
        self,
        origin: str | None = None,
        destination: str | None = None,
        start_date: str | None = None,
        month: str | None = None,
        nights: int | None = None,
        travelers: int | None = None,
        total_budget_usd: float | None = None,
        interests: list[str] | None = None,
        pace: str | None = None,
        weather_pref: str | None = None,
    ) -> dict[str, Any]:
        """Update the user's trip requirements. Pass only the fields the user stated.

        Args:
            origin: Departure hub city, e.g. "Cairo" or "London".
            destination: A destination the user explicitly asked for, if any.
            start_date: Exact start date as YYYY-MM-DD, if known.
            month: Travel month when no exact date is known, e.g. "March".
            nights: Number of nights.
            travelers: Number of travelers.
            total_budget_usd: Total trip budget in USD for all travelers.
            interests: Interest categories such as food, history, nature, nightlife, art, wellness, family.
            pace: One of relaxed, balanced, packed.
            weather_pref: One of warm, mild, cool, any.
        """

        async def operation() -> dict[str, Any]:
            requirements = self.state.requirements
            previous = requirements.model_copy(deep=True)
            errors: list[str] = []
            notes: list[str] = []

            if origin is not None:
                resolved = origin_id(self.providers.world, origin)
                if resolved is None:
                    errors.append(f"Unknown origin city: {origin}.")
                else:
                    requirements.origin = resolved
            if destination is not None:
                resolved_destination = destination_id(self.providers.world, destination)
                if resolved_destination is None:
                    errors.append(f"Unknown destination: {destination}.")
                else:
                    requirements.destination_preference = resolved_destination
            if start_date is not None:
                try:
                    parsed = date.fromisoformat(start_date)
                    requirements.start_date = parsed
                    requirements.month = MONTH_NAMES[parsed.month - 1]
                except ValueError:
                    errors.append("start_date must be an ISO date such as 2026-03-10.")
            if month is not None:
                number = parse_month(month)
                if number is None:
                    errors.append(f"Unknown month: {month}.")
                else:
                    requirements.month = MONTH_NAMES[number - 1]
            if nights is not None:
                if nights < 1:
                    errors.append("nights must be at least 1.")
                else:
                    requirements.nights = nights
            if travelers is not None:
                if travelers < 1:
                    errors.append("travelers must be at least 1.")
                else:
                    requirements.travelers = travelers
            if total_budget_usd is not None:
                if total_budget_usd <= 0:
                    errors.append("total_budget_usd must be positive.")
                else:
                    requirements.total_budget_usd = float(total_budget_usd)
            if interests is not None:
                normalized = normalize_interests(interests)
                if normalized:
                    requirements.interests = normalized
                else:
                    errors.append(
                        "interests must include at least one of: food, history, nature, "
                        "nightlife, art, wellness, family."
                    )
            if pace is not None:
                value = pace.strip().lower()
                if value in {"relaxed", "balanced", "packed"}:
                    requirements.pace = value  # type: ignore[assignment]
                else:
                    errors.append("pace must be relaxed, balanced or packed.")
            if weather_pref is not None:
                value = weather_pref.strip().lower()
                if value in {"warm", "mild", "cool", "any"}:
                    requirements.weather_pref = value  # type: ignore[assignment]
                else:
                    errors.append("weather_pref must be warm, mild, cool or any.")

            route_changed = (
                previous.origin != requirements.origin
                or previous.destination_preference != requirements.destination_preference
                or previous.start_date != requirements.start_date
                or previous.month != requirements.month
                or previous.nights != requirements.nights
                or previous.travelers != requirements.travelers
            )
            if route_changed and self.state.destination is not None:
                self.state.reset_plan()
                notes.append("Plan cleared because the trip basics changed.")
            elif previous.total_budget_usd != requirements.total_budget_usd:
                self.state.budget = None
                notes.append("Budget will be recomputed for the new amount.")

            if self.state.destination and requirements.origin:
                dest = self.providers.world.destinations.get(self.state.destination.id)
                if dest is not None and requirements.origin == dest["id"]:
                    errors.append("Origin and destination cannot be the same city.")

            return {
                "requirements": requirements.model_dump(mode="json"),
                "missing": missing_requirements(requirements),
                "errors": errors,
                "notes": notes,
                "ready_for_scout": not missing_requirements(requirements) and not errors,
            }

        args = {
            "origin": origin,
            "destination": destination,
            "start_date": start_date,
            "month": month,
            "nights": nights,
            "travelers": travelers,
            "total_budget_usd": total_budget_usd,
            "interests": interests,
            "pace": pace,
            "weather_pref": weather_pref,
        }
        return await self._run("update_requirements", args, operation)

    async def get_trip_summary(self) -> dict[str, Any]:
        """Return the current trip state summary: requirements, selections and budget."""

        async def operation() -> dict[str, Any]:
            state = self.state
            return {
                "requirements": state.requirements.model_dump(mode="json"),
                "missing": missing_requirements(state.requirements),
                "destination": state.destination.model_dump(mode="json")
                if state.destination
                else None,
                "flight": state.flight.model_dump(mode="json") if state.flight else None,
                "hotel": state.hotel.model_dump(mode="json") if state.hotel else None,
                "budget": state.budget.model_dump(mode="json") if state.budget else None,
                "itinerary_days": len(state.days),
                "stops": sum(len(day.stops) for day in state.days),
                "conflicts": [item.model_dump(mode="json") for item in state.conflicts],
            }

        return await self._run("get_trip_summary", {}, operation)
