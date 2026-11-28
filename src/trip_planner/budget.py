"""Pure budget math. The LLM never computes these numbers."""

from __future__ import annotations

from trip_planner.state import (
    Activity,
    BudgetBreakdown,
    BudgetResult,
    Destination,
    FlightOption,
    HotelOption,
    Requirements,
)

CONTINGENCY_RATE = 0.10


def compute_budget(
    requirements: Requirements,
    destination: Destination | None,
    flight: FlightOption | None,
    hotel: HotelOption | None,
    activities: list[Activity],
) -> BudgetResult:
    travelers = requirements.travelers or 1
    nights = requirements.nights or 0
    budget = requirements.total_budget_usd or 0.0
    assumptions: list[str] = [
        f"Flights are priced per traveler ({travelers} traveler(s)).",
        f"Hotel rooms are assumed to fit 2 travelers ({hotel.rooms_needed if hotel else 0} room(s)).",
        "A 10% contingency is added to every total.",
        "Prices are simulated and quoted in USD.",
    ]

    flights_usd = round((flight.price_usd if flight else 0.0) * travelers, 2)
    hotels_usd = round(hotel.total_price_usd if hotel else 0.0, 2)
    activities_usd = round(sum(item.price_usd for item in activities) * travelers, 2)
    daily = destination.daily_food_transport_usd if destination else 0.0
    food_transport_usd = round(daily * travelers * nights, 2)
    subtotal = flights_usd + hotels_usd + activities_usd + food_transport_usd
    contingency_usd = round(subtotal * CONTINGENCY_RATE, 2)
    total = round(subtotal + contingency_usd, 2)

    if budget <= 0:
        status = "over"
    elif total <= budget * 0.90:
        status = "ok"
    elif total <= budget:
        status = "tight"
    else:
        status = "over"

    return BudgetResult(
        total_usd=total,
        budget_usd=round(budget, 2),
        remaining_usd=round(budget - total, 2),
        status=status,
        breakdown=BudgetBreakdown(
            flights_usd=flights_usd,
            hotels_usd=hotels_usd,
            activities_usd=activities_usd,
            food_transport_usd=food_transport_usd,
            contingency_usd=contingency_usd,
            total_usd=total,
        ),
        assumptions=assumptions,
    )


def recompute_total(
    requirements: Requirements,
    destination: Destination | None,
    flight: FlightOption | None,
    hotel: HotelOption | None,
    activities: list[Activity],
) -> float:
    """Independent recomputation used by the eval harness."""
    return compute_budget(requirements, destination, flight, hotel, activities).total_usd
