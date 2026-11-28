"""Itinerary tools: activities, selection and deterministic validation."""

from __future__ import annotations

from typing import Any

from trip_planner.scheduler import STOPS_BY_PACE, build_itinerary, validate_itinerary
from trip_planner.state import Activity, ClimateMonth
from trip_planner.tools.base import ToolBox
from trip_planner.tools.util import destination_id, resolve_start_date


class ItineraryTools(ToolBox):
    def _destination(self, value: str | None) -> str | None:
        if value:
            return destination_id(self.providers.world, value)
        return self.state.destination.id if self.state.destination else None

    async def search_activities(
        self, destination: str | None = None, interests: list[str] | None = None
    ) -> dict[str, Any]:
        """Find activities for the selected destination, filtered by interest.

        Args:
            destination: Destination id or name; defaults to the selected destination.
            interests: Interest categories to filter by; defaults to requirements.
        """

        async def operation() -> dict[str, Any]:
            destination_value = self._destination(destination)
            if not destination_value:
                return {"error": "Select a destination before searching activities."}
            wanted = interests or self.state.requirements.interests or None
            options = await self.providers.activities.search_activities(
                destination_value, wanted
            )
            counts: dict[str, int] = {}
            for item in options:
                counts[item.category] = counts.get(item.category, 0) + 1
            nights = self.state.requirements.nights or 1
            stops = STOPS_BY_PACE.get(self.state.requirements.pace or "balanced", 3)
            required = nights * stops
            total_available = len(options)
            if len(options) < required:
                fallback = await self.providers.activities.search_activities(
                    destination_value, None
                )
                total_available = len({item.id for item in options} | {item.id for item in fallback})
            suitable = len(options) >= required or (
                total_available >= required and len(options) >= required * 0.35
            )
            return {
                "destination": destination_value,
                "interests": wanted or [],
                "activities": [item.model_dump(mode="json") for item in options[:10]],
                "total_found": len(options),
                "total_available": total_available,
                "category_counts": counts,
                "required_for_itinerary": required,
                "suitable": suitable,
                "next_step": (
                    "Call validate_itinerary to build the plan."
                    if suitable
                    else "Too few suitable activities: hand off to Scout to reconsider the destination."
                ),
            }

        return await self._run(
            "search_activities",
            {"destination": destination, "interests": interests},
            operation,
        )

    async def add_activity(self, activity_id: str) -> dict[str, Any]:
        """Add an activity to the itinerary selection.

        Args:
            activity_id: Activity id returned by search_activities.
        """

        async def operation() -> dict[str, Any]:
            activity = await self.providers.activities.get_activity(activity_id)
            if activity is None:
                return {"error": f"Unknown activity id: {activity_id}."}
            if self.state.destination and activity.destination != self.state.destination.id:
                return {"error": "That activity belongs to a different destination."}
            if activity_id not in self.state.selected_activity_ids:
                self.state.selected_activity_ids.append(activity_id)
            return {
                "activity": activity.model_dump(mode="json"),
                "selected_count": len(self.state.selected_activity_ids),
                "selected_activity_ids": list(self.state.selected_activity_ids),
            }

        return await self._run("add_activity", {"activity_id": activity_id}, operation)

    async def remove_activity(self, activity_id: str) -> dict[str, Any]:
        """Remove an activity from the itinerary selection.

        Args:
            activity_id: Activity id to remove.
        """

        async def operation() -> dict[str, Any]:
            if activity_id in self.state.selected_activity_ids:
                self.state.selected_activity_ids.remove(activity_id)
            return {
                "removed": activity_id,
                "selected_count": len(self.state.selected_activity_ids),
                "selected_activity_ids": list(self.state.selected_activity_ids),
            }

        return await self._run("remove_activity", {"activity_id": activity_id}, operation)

    async def validate_itinerary(self) -> dict[str, Any]:
        """Build the day-by-day itinerary and validate every constraint."""

        async def operation() -> dict[str, Any]:
            state = self.state
            destination = state.destination
            requirements = state.requirements
            if destination is None:
                return {"error": "Select a destination before validating the itinerary."}
            start = resolve_start_date(requirements)
            if start is None:
                return {"error": "A start date or month is required."}
            nights = requirements.nights or 1
            stops_per_day = STOPS_BY_PACE.get(requirements.pace or "balanced", 3)
            required = nights * stops_per_day

            activities: list[Activity] = []
            if state.selected_activity_ids:
                for activity_id in state.selected_activity_ids:
                    activity = await self.providers.activities.get_activity(activity_id)
                    if activity is not None:
                        activities.append(activity)
                suitable_count = len(activities)
            else:
                matching = await self.providers.activities.search_activities(
                    destination.id, requirements.interests or None
                )
                suitable_count = len(matching)
                activities = list(matching)
                if len(matching) < required:
                    fallback = await self.providers.activities.search_activities(
                        destination.id, None
                    )
                    seen = {item.id for item in activities}
                    for item in fallback:
                        if item.id not in seen:
                            activities.append(item)
                            seen.add(item.id)

            climate_raw = self.providers.world.climate.get(destination.id, [])
            climate = [ClimateMonth(**item) for item in climate_raw]
            days = build_itinerary(
                destination.id,
                activities,
                start,
                nights,
                requirements.pace,
                climate,
                selected_ids=state.selected_activity_ids or None,
            )
            state.days = days
            used = [stop.activity_id for day in days for stop in day.stops]
            if used:
                state.selected_activity_ids = used
            by_id = {
                activity.id: activity
                for activity in (
                    self.providers.world.activity(activity_id) for activity_id in used
                )
                if activity is not None
            }
            validation = validate_itinerary(days, by_id)
            reasons = list(validation["reasons"])
            sparse = (
                len(activities) < required
                or suitable_count < required * 0.35
            )
            if sparse:
                reasons.insert(
                    0,
                    f"Only {suitable_count} activities match the interests and "
                    f"{len(activities)} are available for {required} planned stops.",
                )
            valid = bool(validation["valid"]) and not sparse
            return {
                "valid": valid,
                "reasons": reasons,
                "sparse": sparse,
                "suitable_count": suitable_count,
                "required_count": required,
                "days": [day.model_dump(mode="json") for day in days],
                "stops": len(used),
                "next_step": (
                    "Hand off to Budget for the final check."
                    if valid
                    else "Hand off to Scout because the destination lacks suitable activities."
                    if sparse
                    else "Fix the listed problems and validate again."
                ),
            }

        return await self._run("validate_itinerary", {}, operation)
