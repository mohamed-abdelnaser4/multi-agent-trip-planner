from __future__ import annotations

from trip_planner.guards import estimate_cost, handoff_pair_limit_reached, over_cost_limit


def test_cost_estimate() -> None:
    assert estimate_cost(100_000, 1_000_000) == 0.51
    assert estimate_cost(1_000_000, 1_000_000) == 0.95
    assert estimate_cost(273_000, 1_000_000) == 0.8046
    assert estimate_cost(0, 0) == 0.0


def test_limits() -> None:
    assert over_cost_limit(0.31)
    assert not over_cost_limit(0.30)
    assert handoff_pair_limit_reached(4)
    assert not handoff_pair_limit_reached(3)
