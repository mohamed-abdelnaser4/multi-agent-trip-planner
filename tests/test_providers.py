from __future__ import annotations

from datetime import date

import pytest

from trip_planner.config import settings
from trip_planner.providers.base import ProviderError
from trip_planner.providers.mock import MockProviders


async def _outcomes(failure_rate: float) -> list[bool]:
    providers = MockProviders(failure_rate=failure_rate)
    results: list[bool] = []
    for _ in range(20):
        try:
            await providers.flights.search_flights("cairo", "nairobi", date(2027, 3, 10))
            results.append(True)
        except ProviderError as exc:
            assert exc.retryable
            results.append(False)
    return results


async def test_fault_injection_is_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mock_latency_ms", 0)
    first = await _outcomes(0.5)
    second = await _outcomes(0.5)
    assert first == second
    assert any(first)
    assert not all(first)


async def test_full_failure_rate_always_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mock_latency_ms", 0)
    providers = MockProviders(failure_rate=1.0)
    with pytest.raises(ProviderError):
        await providers.hotels.search_hotels("nairobi", date(2027, 3, 10), 5, 2)
