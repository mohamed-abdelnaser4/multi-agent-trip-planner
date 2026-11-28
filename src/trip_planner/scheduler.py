"""Deterministic day-by-day itinerary builder and validator."""

from __future__ import annotations

import math
from datetime import date

from trip_planner.state import Activity, ClimateMonth, DayPlan, DayStop

STOPS_BY_PACE = {"relaxed": 2, "balanced": 3, "packed": 4}
DAILY_TIME_CAP_MIN = 9 * 60
TRAVEL_MIN_BETWEEN_STOPS = 25


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _format(minutes_from_midnight: int) -> str:
    hours, minutes = divmod(minutes_from_midnight, 60)
    return f"{hours:02d}:{minutes:02d}"


def _fits_window(activity: Activity, start: int, duration: int) -> bool:
    return start >= activity.open_hour * 60 and start + duration <= activity.close_hour * 60


def _preferred(activities: list[Activity], rainy: float) -> list[Activity]:
    if rainy >= 0.40:
        return sorted(activities, key=lambda a: (not a.indoor, -a.rating))
    return sorted(activities, key=lambda a: (a.indoor, -a.rating))


def build_itinerary(
    destination_id: str,
    activities: list[Activity],
    start_date: date,
    nights: int,
    pace: str | None,
    climate: list[ClimateMonth],
    *,
    selected_ids: list[str] | None = None,
) -> list[DayPlan]:
    """Build a deterministic itinerary, clustering stops by proximity."""
    days_count = max(1, nights)
    stops_per_day = STOPS_BY_PACE.get(pace or "balanced", 3)
    rainy_by_month = {item.month: item.rainy_day_share for item in climate}

    pool = [item for item in activities if item.destination == destination_id]
    if selected_ids:
        selected = set(selected_ids)
        pool = [item for item in pool if item.id in selected]
    if not pool:
        return [
            DayPlan(
                day_index=index + 1,
                date=date.fromordinal(start_date.toordinal() + index),
                stops=[],
                notes=["No suitable activities were found for this destination."],
            )
            for index in range(days_count)
        ]

    used: set[str] = set()
    plans: list[DayPlan] = []
    for index in range(days_count):
        day_date = date.fromordinal(start_date.toordinal() + index)
        rainy = rainy_by_month.get(day_date.month, 0.3)
        available = [
            item
            for item in pool
            if item.id not in used
            and (item.closed_weekday is None or day_date.weekday() != item.closed_weekday)
        ]
        available = _preferred(available, rainy)
        if not available:
            plans.append(
                DayPlan(
                    day_index=index + 1,
                    date=day_date,
                    stops=[],
                    notes=["No open activities remained for this day."],
                )
            )
            continue

        chosen: list[Activity] = [available[0]]
        cursor = available[0]
        while len(chosen) < stops_per_day:
            remaining = [item for item in available if item.id not in {a.id for a in chosen}]
            if not remaining:
                break
            remaining.sort(
                key=lambda item: (
                    haversine_km(cursor.lat, cursor.lon, item.lat, item.lon),
                    -item.rating,
                )
            )
            chosen.append(remaining[0])
            cursor = remaining[0]

        stops: list[DayStop] = []
        clock = 9 * 60
        spent = 0
        for activity in chosen:
            start = max(clock, activity.open_hour * 60)
            duration = activity.duration_min
            if not _fits_window(activity, start, duration):
                start = activity.open_hour * 60
            if not _fits_window(activity, start, duration):
                continue
            travel = TRAVEL_MIN_BETWEEN_STOPS if stops else 0
            if spent + travel + duration > DAILY_TIME_CAP_MIN:
                continue
            start += travel
            spent += travel + duration
            stops.append(
                DayStop(
                    activity_id=activity.id,
                    name=activity.name,
                    category=activity.category,
                    start_time=_format(start),
                    end_time=_format(start + duration),
                    price_usd=activity.price_usd,
                    indoor=activity.indoor,
                    lat=activity.lat,
                    lon=activity.lon,
                )
            )
            used.add(activity.id)
            clock = start + duration + TRAVEL_MIN_BETWEEN_STOPS

        notes = []
        if rainy >= 0.45:
            notes.append("Wet-weather day: indoor stops prioritised.")
        if len(stops) < stops_per_day:
            notes.append("Fewer stops than usual because of opening hours or travel time.")
        plans.append(
            DayPlan(day_index=index + 1, date=day_date, stops=stops, notes=notes)
        )
    return plans


def validate_itinerary(
    days: list[DayPlan], activities_by_id: dict[str, Activity]
) -> dict:
    reasons: list[str] = []
    seen: set[str] = set()
    if not days:
        reasons.append("The itinerary has no days.")
    for day in days:
        if not day.stops:
            reasons.append(f"Day {day.day_index} has no stops.")
        total_minutes = 0
        for stop in day.stops:
            if stop.activity_id in seen:
                reasons.append(f"{stop.activity_id} is scheduled more than once.")
            seen.add(stop.activity_id)
            activity = activities_by_id.get(stop.activity_id)
            if activity is None:
                reasons.append(f"{stop.activity_id} does not exist in the provider.")
                continue
            if activity.closed_weekday is not None and day.date.weekday() == activity.closed_weekday:
                reasons.append(
                    f"{activity.name} is scheduled on its closed day ({day.date.isoformat()})."
                )
            try:
                start_h, start_m = (int(part) for part in stop.start_time.split(":"))
                end_h, end_m = (int(part) for part in stop.end_time.split(":"))
            except ValueError:
                reasons.append(f"{stop.activity_id} has an invalid time.")
                continue
            total_minutes += (end_h * 60 + end_m) - (start_h * 60 + start_m)
        if total_minutes > DAILY_TIME_CAP_MIN:
            reasons.append(
                f"Day {day.day_index} exceeds the {DAILY_TIME_CAP_MIN // 60}h time cap."
            )
    return {"valid": not reasons, "reasons": reasons, "stops": len(seen)}
