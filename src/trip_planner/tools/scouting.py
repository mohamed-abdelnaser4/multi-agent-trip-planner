"""Scout tools: destination shortlist, climate and selection."""

from __future__ import annotations

from datetime import date
from typing import Any

from trip_planner.pricing import estimate_flight_price, weather_band, weather_fit
from trip_planner.state import Candidate, ClimateMonth, Conflict, Destination
from trip_planner.tools.base import ToolBox
from trip_planner.tools.util import (
    clamp,
    destination_id,
    haversine_km,
    parse_month,
    resolve_start_date,
)

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


class ScoutingTools(ToolBox):
    def _month(self) -> int:
        requirements = self.state.requirements
        month = parse_month(requirements.month)
        if month:
            return month
        start = resolve_start_date(requirements)
        return start.month if start else 1

    async def search_destinations(
        self,
        month: str | None = None,
        weather_pref: str | None = None,
        max_flight_hours: float | None = None,
    ) -> dict[str, Any]:
        """Shortlist destinations that fit the weather, budget, flight time and interests.

        Args:
            month: Travel month; defaults to the requirements.
            weather_pref: warm, mild, cool or any; defaults to the requirements.
            max_flight_hours: Optional maximum flight duration in hours.
        """

        async def operation() -> dict[str, Any]:
            requirements = self.state.requirements
            origin = requirements.origin
            if not origin:
                return {"error": "Origin is required before searching destinations."}
            travel_month = parse_month(month) or self._month()
            pref = (weather_pref or requirements.weather_pref or "any").lower()
            start = resolve_start_date(requirements) or date(2026, travel_month, 10)
            origin_row = self.providers.world.origins[origin]
            travelers = requirements.travelers or 1
            nights = requirements.nights or 1
            budget = requirements.total_budget_usd or 0.0
            interests = requirements.interests

            preferred = requirements.destination_preference
            if preferred and pref in {"warm", "cool"}:
                preferred_climate = [
                    ClimateMonth(**item)
                    for item in self.providers.world.climate[preferred]
                ]
                preferred_month = next(
                    item for item in preferred_climate if item.month == travel_month
                )
                preferred_band = weather_band(preferred_month.avg_high_c)
                if preferred_band != pref:
                    message = (
                        f"{self.providers.world.destinations[preferred]['name']} is "
                        f"{preferred_band} in {MONTH_NAMES[travel_month - 1]} "
                        f"(avg high {preferred_month.avg_high_c}°C), not {pref}."
                    )
                    self.state.conflicts.append(
                        Conflict(
                            type="weather",
                            message=message,
                            from_agent="Scout",
                            to_agent="Concierge",
                        )
                    )
                    return {
                        "conflict": {
                            "type": "weather",
                            "destination": preferred,
                            "message": message,
                        },
                        "candidates": [],
                        "total_found": 0,
                        "next_step": "Hand off to Concierge to negotiate weather or dates.",
                    }
            candidates: list[Candidate] = []
            for dest_id, dest_row in self.providers.world.destinations.items():
                if dest_id == origin:
                    continue
                climate_raw = self.providers.world.climate[dest_id]
                climate = [ClimateMonth(**item) for item in climate_raw]
                month_row = next(item for item in climate if item.month == travel_month)
                band = weather_band(month_row.avg_high_c)
                fit = weather_fit(month_row.avg_high_c, pref)
                distance = haversine_km(
                    origin_row["lat"], origin_row["lon"], dest_row["lat"], dest_row["lon"]
                )
                duration = int(distance / 12.0) + 55
                if distance > 6000:
                    duration += 110
                flight_price = estimate_flight_price(
                    distance, start, float(dest_row["lat"])
                )
                rooms = max(1, (travelers + 1) // 2)
                hotel_base = self.providers.world.cost_tiers[str(dest_row["cost_tier"])]["hotel_base"]
                estimated_total = (
                    flight_price * travelers
                    + hotel_base * nights * rooms
                    + dest_row["daily_food_transport_usd"] * nights * travelers
                    + 45 * nights * travelers
                ) * 1.10
                cost_fit = clamp(budget / estimated_total) if budget else 0.5
                coverage = 1.0
                covered = 0
                if interests:
                    categories = {
                        item["category"]
                        for item in self.providers.world.activities_by_destination.get(
                            dest_id, []
                        )
                    }
                    covered = sum(1 for interest in interests if interest in categories)
                    coverage = covered / len(interests)
                flight_fit = clamp(1.0 - duration / (14 * 60))
                score = round(
                    0.45 * fit + 0.20 * cost_fit + 0.20 * coverage + 0.15 * flight_fit, 3
                )
                reasons = [
                    f"{band} in {MONTH_NAMES[travel_month - 1]} (avg high {month_row.avg_high_c}°C)",
                    f"cost tier {dest_row['cost_tier']} of 4",
                    f"about {duration // 60}h {duration % 60:02d}m by air",
                    f"covers {covered if interests else 0}/{len(interests)} interests",
                ]
                if max_flight_hours is not None and duration > max_flight_hours * 60:
                    continue
                if pref in {"warm", "cool"} and fit < 0.9 and dest_id != preferred:
                    continue
                candidates.append(
                    Candidate(
                        destination_id=dest_id,
                        name=dest_row["name"],
                        country=dest_row["country"],
                        cost_tier=int(dest_row["cost_tier"]),
                        travel_month=travel_month,
                        avg_high_c=month_row.avg_high_c,
                        avg_low_c=month_row.avg_low_c,
                        rainy_day_share=month_row.rainy_day_share,
                        weather_band=band,
                        flight_duration_min=duration,
                        estimated_flight_usd=flight_price,
                        fit_score=score,
                        reasons=reasons,
                    )
                )

            if preferred and preferred in self.providers.world.destinations:
                preferred_candidate = next(
                    (item for item in candidates if item.destination_id == preferred), None
                )
                if preferred_candidate is None:
                    raw = [
                        ClimateMonth(**item)
                        for item in self.providers.world.climate[preferred]
                    ]
                    month_row = next(item for item in raw if item.month == travel_month)
                    band = weather_band(month_row.avg_high_c)
                    if pref in {"warm", "cool"} and band != pref:
                        conflict = {
                            "type": "weather",
                            "destination": preferred,
                            "message": (
                                f"{self.providers.world.destinations[preferred]['name']} is "
                                f"{band} in {MONTH_NAMES[travel_month - 1]} "
                                f"(avg high {month_row.avg_high_c}°C), not {pref}."
                            ),
                        }
                        self.state.conflicts.append(
                            Conflict(
                                type="weather",
                                message=conflict["message"],
                                from_agent="Scout",
                                to_agent="Concierge",
                            )
                        )
                        return {
                            "conflict": conflict,
                            "candidates": [],
                            "total_found": 0,
                            "next_step": "Hand off to Concierge to negotiate weather or dates.",
                        }
                elif preferred_candidate is not None:
                    preferred_candidate.reasons.insert(0, "User's preferred destination")
                    preferred_candidate.fit_score = 1.0
                    candidates = [preferred_candidate] + [
                        item for item in candidates if item.destination_id != preferred
                    ]

            candidates.sort(key=lambda item: item.fit_score, reverse=True)
            self.state.candidates = candidates[:8]
            if not candidates:
                conflict = {
                    "type": "weather",
                    "message": f"No destination is {pref} in {MONTH_NAMES[travel_month - 1]}.",
                }
                self.state.conflicts.append(
                    Conflict(
                        type="weather",
                        message=conflict["message"],
                        from_agent="Scout",
                        to_agent="Concierge",
                    )
                )
                return {
                    "conflict": conflict,
                    "candidates": [],
                    "total_found": 0,
                    "next_step": "Hand off to Concierge to negotiate dates or weather.",
                }
            return {
                "travel_month": travel_month,
                "candidates": [item.model_dump(mode="json") for item in candidates[:8]],
                "total_found": len(candidates),
                "recommended": candidates[0].destination_id,
                "next_step": "Call select_destination with the recommended or agreed destination.",
            }

        return await self._run(
            "search_destinations",
            {"month": month, "weather_pref": weather_pref, "max_flight_hours": max_flight_hours},
            operation,
        )

    async def get_climate(
        self, destination: str, month: str | None = None
    ) -> dict[str, Any]:
        """Return monthly climate data for a destination and the travel month.

        Args:
            destination: Destination id or name.
            month: Month to highlight; defaults to the requirements.
        """

        async def operation() -> dict[str, Any]:
            resolved = destination_id(self.providers.world, destination)
            if resolved is None:
                return {"error": f"Unknown destination: {destination}."}
            travel_month = parse_month(month) or self._month()
            raw = self.providers.world.climate[resolved]
            months = [ClimateMonth(**item) for item in raw]
            selected = next(item for item in months if item.month == travel_month)
            return {
                "destination": resolved,
                "destination_name": self.providers.world.destinations[resolved]["name"],
                "month": travel_month,
                "month_name": MONTH_NAMES[travel_month - 1],
                "avg_high_c": selected.avg_high_c,
                "avg_low_c": selected.avg_low_c,
                "rainy_day_share": selected.rainy_day_share,
                "weather_band": weather_band(selected.avg_high_c),
                "months": [item.model_dump(mode="json") for item in months],
            }

        return await self._run(
            "get_climate", {"destination": destination, "month": month}, operation
        )

    async def select_destination(self, destination: str) -> dict[str, Any]:
        """Select a destination and clear any downstream flight, hotel and itinerary.

        Args:
            destination: Destination id or name from the shortlist.
        """

        async def operation() -> dict[str, Any]:
            resolved = destination_id(self.providers.world, destination)
            if resolved is None:
                return {"error": f"Unknown destination: {destination}."}
            row = self.providers.world.destinations[resolved]
            destination_model = Destination(**row)
            if self.state.destination and self.state.destination.id != resolved:
                self.state.flight = None
                self.state.hotel = None
                self.state.days = []
                self.state.selected_activity_ids = []
                self.state.budget = None
            self.state.destination = destination_model
            return {
                "destination": destination_model.model_dump(mode="json"),
                "next_step": "Hand off to Logistics to find flights and a hotel.",
            }

        return await self._run(
            "select_destination", {"destination": destination}, operation
        )
