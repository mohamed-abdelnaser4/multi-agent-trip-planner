"""Small helpers shared by the agent tools."""

from __future__ import annotations

import math
from datetime import date

from trip_planner.config import settings
from trip_planner.providers.mock import WorldData
from trip_planner.state import Requirements

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

MONTHS = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}


def parse_month(value: str | int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 12 else None
    text = str(value).strip().lower()
    if text.isdigit():
        number = int(text)
        return number if 1 <= number <= 12 else None
    return MONTHS.get(text)


def resolve_start_date(requirements: Requirements) -> date | None:
    if requirements.start_date:
        return requirements.start_date
    month = parse_month(requirements.month)
    today = settings.today
    if month is None:
        month = today.month + 1
        year = today.year
        if month > 12:
            month = 1
            year += 1
        return date(year, month, 10)
    year = today.year if month >= today.month else today.year + 1
    return date(year, month, 10)


def origin_id(world: WorldData, value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().lower()
    if text in world.origins:
        return text
    for oid, origin in world.origins.items():
        if origin["name"].lower() == text:
            return oid
    return None


def destination_id(world: WorldData, value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().lower()
    if text in world.destinations:
        return text
    for did, dest in world.destinations.items():
        if dest["name"].lower() == text:
            return did
        if text in dest["name"].lower():
            return did
    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def truncate(text: str, limit: int = 320) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
