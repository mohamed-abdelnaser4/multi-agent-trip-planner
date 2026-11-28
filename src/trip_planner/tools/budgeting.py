"""Budget tools: deterministic totals and overrun explanations."""

from __future__ import annotations

from typing import Any

from trip_planner.budget import compute_budget
from trip_planner.scheduler import STOPS_BY_PACE
from trip_planner.state import Activity
from trip_planner.tools.base import ToolBox
from trip_planner.tools.requirements import missing_requirements


class BudgetTools(ToolBox):
    async def _activities(self) -> tuple[list[Activity], bool]:
        state = self.state
        if state.selected_activity_ids:
            items: list[Activity] = []
            for activity_id in state.selected_activity_ids:
                activity = await self.providers.activities.get_activity(activity_id)
                if activity is not None:
                    items.append(activity)
            return items, False
        destination = state.destination
        if destination is None:
            return [], False
        options = await self.providers.activities.search_activities(
            destination.id, state.requirements.interests or None
        )
        nights = state.requirements.nights or 1
        stops = STOPS_BY_PACE.get(state.requirements.pace or "balanced", 3)
        return options[: nights * stops], True

    async def compute_budget(self) -> dict[str, Any]:
        """Compute the trip total, remaining budget and status (ok, tight, over)."""

        async def operation() -> dict[str, Any]:
            state = self.state
            requirements = state.requirements
            missing = missing_requirements(requirements)
            if missing:
                return {"error": "Missing requirements.", "missing": missing}
            if state.destination is None:
                return {"error": "Select a destination before computing the budget."}
            activities, estimated = await self._activities()
            result = compute_budget(
                requirements, state.destination, state.flight, state.hotel, activities
            )
            if estimated and activities:
                result.assumptions.append(
                    "Activities are estimated from the top-rated options until the itinerary is built."
                )
            state.budget = result
            over_by = max(0.0, result.total_usd - result.budget_usd)
            suggestions: list[str] = []
            if result.status == "over":
                suggestions.append(
                    f"Over budget by ${over_by:,.0f}: try a cheaper hotel tier or different dates."
                )
                if state.hotel and state.hotel.stars > 3:
                    suggestions.append("A 3-star hotel would reduce the hotel line.")
                if state.flight and state.flight.fare_class != "saver":
                    suggestions.append("The saver fare is cheaper than the selected fare.")
            return {
                "budget": result.model_dump(mode="json"),
                "status": result.status,
                "total_usd": result.total_usd,
                "remaining_usd": result.remaining_usd,
                "over_by_usd": round(over_by, 2),
                "activities_estimated": estimated,
                "suggestions": suggestions,
                "next_step": (
                    "Hand off to Logistics with a specific cheaper-option request."
                    if result.status == "over"
                    else "Hand off to Itinerary to build the days."
                ),
            }

        return await self._run("compute_budget", {}, operation)

    async def get_trip_summary(self) -> dict[str, Any]:
        """Return the current trip summary including the latest budget."""

        async def operation() -> dict[str, Any]:
            state = self.state
            return {
                "requirements": state.requirements.model_dump(mode="json"),
                "destination": state.destination.model_dump(mode="json")
                if state.destination
                else None,
                "flight": state.flight.model_dump(mode="json") if state.flight else None,
                "hotel": state.hotel.model_dump(mode="json") if state.hotel else None,
                "budget": state.budget.model_dump(mode="json") if state.budget else None,
                "itinerary_days": len(state.days),
            }

        return await self._run("get_trip_summary", {}, operation)
