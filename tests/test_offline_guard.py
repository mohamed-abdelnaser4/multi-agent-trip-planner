from __future__ import annotations

import pytest

from trip_planner.config import settings
from trip_planner.offline import OfflineConductor
from trip_planner.session import Session


def test_handoff_loop_guard_returns_to_concierge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "max_handoffs_between_pair", 1)
    session = Session()
    conductor = OfflineConductor(session)
    first = conductor._handoff("Scout", "Logistics", "first")
    second = conductor._handoff("Scout", "Logistics", "second")
    assert next(event for event in first if event.type == "handoff").to == "Logistics"
    assert next(event for event in second if event.type == "handoff").to == "Concierge"
    assert session.state.conflicts[-1].type == "handoff_loop"
    assert session.handoff_counts[("Scout", "Logistics")] == 2
