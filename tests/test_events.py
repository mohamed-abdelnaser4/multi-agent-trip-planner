from __future__ import annotations

import json

from trip_planner.events import AgentNote, Handoff, MessageDelta, MessageDone, StateUpdate, sse
from trip_planner.state import TripState


def test_handoff_serializes_from_alias() -> None:
    payload = sse(Handoff(from_agent="Budget", to="Logistics", turn=2, reason="cheaper"))
    assert payload["event"] == "handoff"
    data = json.loads(payload["data"])
    assert data["from"] == "Budget"
    assert data["to"] == "Logistics"
    assert "from_agent" not in data


def test_state_update_round_trips() -> None:
    state = TripState()
    payload = sse(StateUpdate(state=state))
    assert payload["event"] == "state_update"
    data = json.loads(payload["data"])
    assert data["state"]["requirements"]["origin"] is None
    assert data["state"]["days"] == []


def test_message_events_are_concierge_only() -> None:
    for event in (MessageDelta(text="hi"), MessageDone(text="hi")):
        payload = sse(event)
        data = json.loads(payload["data"])
        assert "agent" not in data
        assert data["text"] == "hi"


def test_agent_note_serializes_agent_and_text() -> None:
    payload = sse(AgentNote(agent="Scout", text="Shortlisted 6 destinations."))
    assert payload["event"] == "agent_note"
    data = json.loads(payload["data"])
    assert data["agent"] == "Scout"
    assert data["text"] == "Shortlisted 6 destinations."
