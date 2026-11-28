from __future__ import annotations

import json

import pytest

from trip_planner.config import settings
from trip_planner.session import Session
from trip_planner.workflow import run_turn


async def _converse(messages: list[str]) -> tuple[Session, list[dict]]:
    session = Session()
    events: list[dict] = []
    for message in messages:
        async for chunk in run_turn(session, message):
            events.append(json.loads(chunk["data"]))
    return session, events


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "offline_mode", True)
    monkeypatch.setattr(settings, "mock_latency_ms", 0)


async def test_headline_plan() -> None:
    session, events = await _converse(
        [
            (
                "5 days in March from Cairo for two, about $3,000, warm weather, "
                "food and history, relaxed pace"
            )
        ]
    )
    assert not [event for event in events if event["type"] == "error"]
    assert session.state.destination is not None
    assert session.state.destination.id == "nairobi"
    assert session.state.budget is not None
    assert session.state.budget.status == "ok"
    assert len(session.state.days) == 5
    path = [f"{item.from_agent}->{item.to_agent}" for item in session.state.handoff_log]
    assert path == [
        "Concierge->Scout",
        "Scout->Logistics",
        "Logistics->Budget",
        "Budget->Itinerary",
        "Itinerary->Budget",
        "Budget->Concierge",
    ]


async def test_budget_conflict_then_raise() -> None:
    session, events = await _converse(
        ["4 days in Tokyo from London for two, $1,200 total", "Okay, raise it to $5,000"]
    )
    assert any(event["type"] == "awaiting_user" for event in events)
    assert session.state.destination is not None
    assert session.state.destination.id == "tokyo"
    assert session.state.budget is not None
    assert session.state.budget.status == "ok"
    assert session.state.budget.total_usd <= 5000
    assert len(session.state.days) == 4


async def test_weather_conflict_returns_to_concierge() -> None:
    session, events = await _converse(
        ["5 days in January in Reykjavik from London for two, $4,000, warm weather, nature"]
    )
    assert any(event["type"] == "awaiting_user" for event in events)
    assert session.state.destination is None
    assert any(conflict.type == "weather" for conflict in session.state.conflicts)
    assert [f"{item.from_agent}->{item.to_agent}" for item in session.state.handoff_log] == [
        "Concierge->Scout",
        "Scout->Concierge",
    ]


async def test_sold_out_hotel_returns_to_concierge() -> None:
    session, events = await _converse(
        ["3 nights in Rome from London for two on March 15, $4,000, history and art"]
    )
    assert any(event["type"] == "awaiting_user" for event in events)
    assert session.state.destination is not None
    assert session.state.destination.id == "rome"
    assert session.state.hotel is None
    path = [f"{item.from_agent}->{item.to_agent}" for item in session.state.handoff_log]
    assert path[-1] == "Logistics->Concierge"


async def test_sparse_activities_route_to_another_destination() -> None:
    session, events = await _converse(
        ["3 nights in Hallstatt from Berlin for two, $3,000, nightlife"]
    )
    assert any(event["type"] == "awaiting_user" for event in events) is False
    assert session.state.destination is not None
    assert session.state.destination.id != "hallstatt"
    path = [f"{item.from_agent}->{item.to_agent}" for item in session.state.handoff_log]
    assert "Itinerary->Scout" in path
    assert len(session.state.days) == 3


async def test_ambiguous_request_asks_for_core_fields() -> None:
    session, events = await _converse(["I want to plan a trip"])
    assert any(event["type"] == "awaiting_user" for event in events)
    assert session.state.destination is None
    prompt = next(event["prompt"] for event in events if event["type"] == "awaiting_user")
    assert "origin" in prompt
    assert "budget" in prompt


async def test_specialists_never_appear_in_chat() -> None:
    session, events = await _converse(
        [
            (
                "5 days in March from Cairo for two, about $3,000, warm weather, "
                "food and history, relaxed pace"
            )
        ]
    )
    chat_events = [event for event in events if event["type"] in {"message_delta", "message_done"}]
    assert chat_events
    assert all("agent" not in event for event in chat_events)
    notes = [event for event in events if event["type"] == "agent_note"]
    assert {"Scout", "Logistics", "Budget", "Itinerary"} <= {event["agent"] for event in notes}
    assert all("\n" not in event["text"] for event in notes)
    assert any(entry.kind == "agent_note" for entry in session.state.trace)
    assert any(entry.kind == "handoff" for entry in session.state.trace)
