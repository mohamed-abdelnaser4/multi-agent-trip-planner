from __future__ import annotations

from datetime import date

from trip_planner.config import settings
from trip_planner.offline import parse_user_text
from trip_planner.providers.mock import WorldData
from trip_planner.state import Requirements
from trip_planner.tools.requirements import missing_requirements, normalize_interests
from trip_planner.tools.util import resolve_start_date


def test_core_requirements_only() -> None:
    requirements = Requirements(
        origin="cairo",
        nights=5,
        travelers=2,
        total_budget_usd=3000,
    )
    assert missing_requirements(requirements) == []
    assert missing_requirements(Requirements()) == [
        "origin",
        "nights",
        "travelers",
        "total budget in USD",
    ]


def test_default_start_date_is_next_month(monkeypatch) -> None:
    monkeypatch.setattr(settings, "as_of_date", date(2026, 11, 25))
    assert resolve_start_date(Requirements()) == date(2026, 12, 10)
    monkeypatch.setattr(settings, "as_of_date", date(2026, 12, 25))
    assert resolve_start_date(Requirements()) == date(2027, 1, 10)


def test_interest_normalization() -> None:
    assert normalize_interests(["foodie", "museums", "trekking", "unknown"]) == [
        "food",
        "art",
        "nature",
    ]


def test_destination_parsing_excludes_origin() -> None:
    parsed = parse_user_text(
        "3 nights in Hallstatt from Berlin for two, $3,000, nightlife", WorldData()
    )
    assert parsed["origin"] == "berlin"
    assert parsed["destination"] == "hallstatt"
    assert parsed["nights"] == 3
    assert parsed["travelers"] == 2
    assert parsed["total_budget_usd"] == 3000
    assert parsed["interests"] == ["nightlife"]
