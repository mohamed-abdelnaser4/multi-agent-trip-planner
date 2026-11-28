"""Deterministic pricing and availability functions.

No randomness at call time: every value is derived from the item id, the date and
the fixed dataset seed, so the same query always returns the same result.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date

from trip_planner.state import (
    Activity,
    ClimateMonth,
    FlightOption,
    HotelOption,
)

EVENT_MULTIPLIER = 1.6
FLIGHT_UNAVAILABLE_SHARE = 0.08


def stable_unit(*parts: object) -> float:
    """Return a stable pseudo-random float in [0, 1) for the given parts."""
    digest = hashlib.sha256(":".join(str(part) for part in parts).encode()).hexdigest()
    return int(digest[:16], 16) / float(1 << 64)


def month_of(value: date) -> int:
    return value.month


def season_multiplier(value: date, lat: float) -> float:
    """Summer peak in the local hemisphere; range roughly 0.88 to 1.18."""
    peak = 7 if lat >= 0 else 1
    seasonal = math.cos(2 * math.pi * (value.month - peak) / 12.0)
    return 1.0 + 0.15 * seasonal


def weekday_multiplier(value: date) -> float:
    # Friday/Saturday departures cost more; Tuesday/Wednesday less.
    return {0: 0.96, 1: 0.94, 2: 0.95, 3: 1.0, 4: 1.08, 5: 1.06, 6: 1.02}[
        value.weekday()
    ]


def event_for_date(destination_id: str, value: date, events: list[dict]) -> dict | None:
    for event in events:
        if event["destination"] != destination_id:
            continue
        seed_start = date.fromisoformat(event["start_date"])
        for year in (value.year - 1, value.year, value.year + 1):
            try:
                start = date(year, seed_start.month, seed_start.day)
            except ValueError:
                continue
            end = start.fromordinal(start.toordinal() + int(event["days"]) - 1)
            if start <= value <= end:
                return event
    return None


def event_multiplier(destination_id: str, value: date, events: list[dict]) -> float:
    return EVENT_MULTIPLIER if event_for_date(destination_id, value, events) else 1.0


def flight_available(origin: str, destination: str, travel_date: date) -> bool:
    return stable_unit("flight-availability", origin, destination, travel_date) >= (
        FLIGHT_UNAVAILABLE_SHARE
    )


def flight_price(route: dict, travel_date: date, lat: float = 0.0) -> float:
    base = float(route["base_price_usd"])
    noise = 0.9 + 0.2 * stable_unit("flight-price", route["id"], travel_date)
    price = base * season_multiplier(travel_date, lat) * weekday_multiplier(travel_date) * noise
    return round(price, 2)


def estimate_flight_price(distance_km: float, travel_date: date, lat: float = 0.0) -> float:
    if distance_km < 1500:
        per_km = 0.09
    elif distance_km < 5000:
        per_km = 0.07
    else:
        per_km = 0.055
    base = 85.0 + distance_km * per_km
    return round(base * season_multiplier(travel_date, lat) * weekday_multiplier(travel_date), 2)


def build_flight_options(
    route: dict, travel_date: date, lat: float, origin_name: str, destination_name: str
) -> list[FlightOption]:
    available = flight_available(route["origin"], route["destination"], travel_date)
    base = flight_price(route, travel_date, lat)
    stops = int(route["stops"])
    variants = [
        ("saver", 0.9, stops + (1 if route["distance_km"] > 4000 else 0), "Basic fare, no changes"),
        ("standard", 1.0, stops, "Standard fare"),
        ("flex", 1.28, max(0, stops - 1), "Flexible fare, free changes"),
    ]
    options: list[FlightOption] = []
    for fare_class, multiplier, variant_stops, _note in variants:
        options.append(
            FlightOption(
                id=f"{route['id']}-{travel_date.isoformat()}-{fare_class}",
                origin=route["origin"],
                destination=route["destination"],
                travel_date=travel_date,
                price_usd=round(base * multiplier, 2),
                duration_min=int(route["duration_min"]) + variant_stops * 95,
                stops=variant_stops,
                fare_class=fare_class,
                available=available,
                note=None if available else "No seats available on these dates",
            )
        )
    return options


def hotel_nightly_price(hotel: dict, value: date, events: list[dict]) -> float:
    noise = 0.94 + 0.12 * stable_unit("hotel-price", hotel["id"], value)
    weekend = 1.08 if value.weekday() in (4, 5) else 1.0
    price = (
        float(hotel["base_price_usd"])
        * season_multiplier(value, float(hotel.get("lat", 0.0)))
        * event_multiplier(hotel["destination"], value, events)
        * weekend
        * noise
    )
    return round(price, 2)


def hotel_rooms_left(hotel: dict, value: date, events: list[dict]) -> int:
    unit = stable_unit("hotel-rooms", hotel["id"], value)
    if event_for_date(hotel["destination"], value, events):
        # Event weeks: almost everything sells out.
        return 0 if unit < 0.88 else 1 + int(unit * 3)
    return max(1, int(unit * int(hotel["rooms_total"]) * 0.65))


def build_hotel_options(
    hotel: dict, check_in: date, nights: int, travelers: int, events: list[dict]
) -> HotelOption:
    rooms_needed = max(1, math.ceil(travelers / 2))
    total = 0.0
    min_rooms = 10_000
    for offset in range(nights):
        night = date.fromordinal(check_in.toordinal() + offset)
        total += hotel_nightly_price(hotel, night, events)
        min_rooms = min(min_rooms, hotel_rooms_left(hotel, night, events))
    available = min_rooms >= rooms_needed
    return HotelOption(
        id=hotel["id"],
        destination=hotel["destination"],
        name=hotel["name"],
        stars=int(hotel["stars"]),
        rating=float(hotel["rating"]),
        area=hotel["area"],
        nightly_price_usd=round(total / max(1, nights), 2),
        rooms_left=min_rooms,
        rooms_needed=rooms_needed,
        nights=nights,
        total_price_usd=round(total * rooms_needed, 2),
        available=available,
        note=None if available else "Sold out for these dates",
        lat=float(hotel["lat"]) if hotel.get("lat") is not None else None,
        lon=float(hotel["lon"]) if hotel.get("lon") is not None else None,
    )


def activity_is_open(activity: Activity, value: date) -> bool:
    return activity.closed_weekday is None or value.weekday() != activity.closed_weekday


def climate_for_month(months: list[ClimateMonth], month: int) -> ClimateMonth:
    for item in months:
        if item.month == month:
            return item
    return months[0]


def weather_band(avg_high_c: float) -> str:
    if avg_high_c >= 24:
        return "warm"
    if avg_high_c >= 15:
        return "mild"
    return "cool"


def weather_fit(avg_high_c: float, pref: str | None) -> float:
    if pref in (None, "any"):
        return 0.6
    band = weather_band(avg_high_c)
    if band == pref:
        return 1.0
    distance = {"warm": 2, "mild": 1, "cool": 0}
    if abs(distance[band] - distance[pref]) == 1:
        return 0.55
    return 0.1
