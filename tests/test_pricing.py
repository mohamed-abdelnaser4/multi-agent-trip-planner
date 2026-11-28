from __future__ import annotations

from datetime import date

from trip_planner.pricing import (
    build_hotel_options,
    event_for_date,
    event_multiplier,
    flight_available,
    stable_unit,
)
from trip_planner.providers.mock import WorldData


def test_stable_unit_is_deterministic() -> None:
    assert stable_unit("x", 1, date(2026, 3, 10)) == stable_unit("x", 1, date(2026, 3, 10))
    assert 0.0 <= stable_unit("x", 2) < 1.0


def test_flight_availability_is_deterministic() -> None:
    first = flight_available("cairo", "nairobi", date(2027, 3, 10))
    second = flight_available("cairo", "nairobi", date(2027, 3, 10))
    assert first == second


def test_events_recur_annually() -> None:
    world = WorldData()
    assert event_for_date("rome", date(2027, 3, 15), world.events) is not None
    assert event_multiplier("rome", date(2027, 3, 15), world.events) == 1.6
    assert event_for_date("rome", date(2027, 4, 15), world.events) is None


def test_event_week_creates_sold_out_rooms() -> None:
    world = WorldData()
    options = [
        build_hotel_options(hotel, date(2027, 3, 11), 3, 2, world.events)
        for hotel in world.hotels_by_destination["rome"]
    ]
    assert any(not item.available for item in options)
    assert any(item.note == "Sold out for these dates" for item in options)
    assert all(item.lat is not None and item.lon is not None for item in options)
