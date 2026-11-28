from __future__ import annotations

from datetime import date

from trip_planner.scheduler import build_itinerary, validate_itinerary
from trip_planner.state import Activity, ClimateMonth, DayPlan, DayStop


def _activity(index: int, **overrides: object) -> Activity:
    data = {
        "id": f"a{index}",
        "destination": "x",
        "name": f"Activity {index}",
        "category": "food",
        "price_usd": 10,
        "duration_min": 90,
        "indoor": index % 2 == 0,
        "rating": 4.0 + index / 100,
        "open_hour": 9,
        "close_hour": 20,
        "closed_weekday": None,
        "lat": 40.0 + index * 0.01,
        "lon": -3.0 + index * 0.01,
    }
    data.update(overrides)
    return Activity(**data)


def test_build_itinerary_is_deterministic_and_valid() -> None:
    activities = [_activity(index) for index in range(8)]
    climate = [
        ClimateMonth(month=month, avg_high_c=20, avg_low_c=10, rainy_day_share=0.2)
        for month in range(1, 13)
    ]
    first = build_itinerary("x", activities, date(2027, 3, 10), 3, "relaxed", climate)
    second = build_itinerary("x", activities, date(2027, 3, 10), 3, "relaxed", climate)
    assert first == second
    assert len(first) == 3
    ids = [stop.activity_id for day in first for stop in day.stops]
    assert len(ids) == len(set(ids))
    assert len(ids) == 6
    result = validate_itinerary(first, {item.id: item for item in activities})
    assert result["valid"], result["reasons"]


def test_validator_catches_problems() -> None:
    activities = {item.id: item for item in [_activity(0), _activity(1)]}
    days = [
        DayPlan(
            day_index=1,
            date=date(2027, 3, 10),
            stops=[
                DayStop(
                    activity_id="a0",
                    name="A",
                    category="food",
                    start_time="09:00",
                    end_time="10:30",
                    price_usd=1,
                    indoor=False,
                ),
                DayStop(
                    activity_id="a0",
                    name="A",
                    category="food",
                    start_time="11:00",
                    end_time="12:30",
                    price_usd=1,
                    indoor=False,
                ),
                DayStop(
                    activity_id="missing",
                    name="M",
                    category="food",
                    start_time="13:00",
                    end_time="14:00",
                    price_usd=1,
                    indoor=False,
                ),
            ],
        )
    ]
    result = validate_itinerary(days, activities)
    assert not result["valid"]
    assert any("more than once" in reason for reason in result["reasons"])
    assert any("does not exist" in reason for reason in result["reasons"])
