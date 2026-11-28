from __future__ import annotations

from trip_planner.budget import compute_budget
from trip_planner.state import (
    Activity,
    Destination,
    FlightOption,
    HotelOption,
    Requirements,
)


def _inputs() -> tuple[Requirements, Destination, FlightOption, HotelOption, list[Activity]]:
    requirements = Requirements(
        origin="a",
        nights=3,
        travelers=2,
        total_budget_usd=2000,
    )
    destination = Destination(
        id="x",
        name="X",
        country="Y",
        lat=0,
        lon=0,
        cost_tier=2,
        size="large",
        daily_food_transport_usd=100,
    )
    flight = FlightOption(
        id="f",
        origin="a",
        destination="x",
        travel_date="2027-03-10",
        price_usd=200,
        duration_min=100,
        stops=0,
        fare_class="saver",
    )
    hotel = HotelOption(
        id="h",
        destination="x",
        name="H",
        stars=3,
        rating=4.0,
        area="Center",
        nightly_price_usd=100,
        rooms_left=5,
        rooms_needed=1,
        nights=3,
        total_price_usd=300,
    )
    activities = [
        Activity(
            id="a1",
            destination="x",
            name="A1",
            category="food",
            price_usd=50,
            duration_min=60,
            indoor=False,
            rating=4.5,
            open_hour=9,
            close_hour=20,
            lat=0,
            lon=0,
        ),
        Activity(
            id="a2",
            destination="x",
            name="A2",
            category="art",
            price_usd=50,
            duration_min=60,
            indoor=True,
            rating=4.5,
            open_hour=9,
            close_hour=20,
            lat=0,
            lon=0,
        ),
    ]
    return requirements, destination, flight, hotel, activities


def test_budget_math_and_statuses() -> None:
    requirements, destination, flight, hotel, activities = _inputs()
    result = compute_budget(requirements, destination, flight, hotel, activities)
    assert result.breakdown.flights_usd == 400
    assert result.breakdown.hotels_usd == 300
    assert result.breakdown.activities_usd == 200
    assert result.breakdown.food_transport_usd == 600
    assert result.breakdown.contingency_usd == 150
    assert result.total_usd == 1650
    assert result.status == "ok"

    requirements.total_budget_usd = 1750
    assert compute_budget(requirements, destination, flight, hotel, activities).status == "tight"

    requirements.total_budget_usd = 1600
    assert compute_budget(requirements, destination, flight, hotel, activities).status == "over"

    requirements.total_budget_usd = 0
    assert compute_budget(requirements, destination, flight, hotel, activities).status == "over"
