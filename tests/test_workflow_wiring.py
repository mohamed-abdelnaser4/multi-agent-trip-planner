from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from agent_framework import (
    AgentResponse,
    BaseChatClient,
    ChatResponse,
    ChatResponseUpdate,
    Message,
    ResponseStream,
)
from agent_framework.orchestrations import HandoffAgentUserRequest

from trip_planner.config import settings
from trip_planner.session import Session
from trip_planner.workflow import (
    _flush,
    _handle_event,
    _specialist_nudge,
    build_workflow,
    run_turn,
)


class FakeChatClient(BaseChatClient):
    OTEL_PROVIDER_NAME = "fake"

    def get_response(
        self,
        messages: Any,
        *,
        stream: bool = False,
        options: Any = None,
        **kwargs: Any,
    ) -> Any:
        text = "Hello from the fake concierge."
        if stream:

            async def _stream():
                yield ChatResponseUpdate(
                    role="assistant",
                    contents=[{"type": "text", "text": text}],
                )

            return ResponseStream(
                _stream(), finalizer=lambda updates: ChatResponse.from_updates(updates)
            )

        async def _get() -> ChatResponse:
            return ChatResponse(
                messages=[Message(role="assistant", contents=[text])],
                response_id="fake-response",
            )

        return _get()

    async def _inner_get_response(self, *, messages, stream, options, **kwargs):
        raise NotImplementedError


async def test_handoff_wiring_with_fake_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "offline_mode", False)
    session = Session()
    session._workflow = build_workflow(session, FakeChatClient())
    events = []
    async for chunk in run_turn(session, "hello"):
        events.append(json.loads(chunk["data"]))
    kinds = [event["type"] for event in events]
    assert "message_done" in kinds
    assert "awaiting_user" in kinds
    assert "done" in kinds
    assert "error" not in kinds
    done = next(event for event in events if event["type"] == "done")
    assert done["path"][0] == "Concierge"
    message = next(event for event in events if event["type"] == "message_done")
    assert "agent" not in message
    assert message["text"] == "Hello from the fake concierge."


def test_specialist_text_becomes_an_internal_note() -> None:
    session = Session()
    session.current_message["Scout"] = "Shortlist ready.\nHanding off now."
    events = _flush(session, "Scout")
    assert [event.type for event in events] == ["agent_note"]
    assert events[0].agent == "Scout"
    assert events[0].text == "Shortlist ready. Handing off now."
    assert session.state.trace[-1].kind == "agent_note"


def test_concierge_text_is_the_only_chat_message() -> None:
    session = Session()
    session.current_message["Concierge"] = "Hello from the Concierge."
    events = _flush(session, "Concierge")
    assert [event.type for event in events] == ["message_done"]
    assert events[0].text == "Hello from the Concierge."
    assert not hasattr(events[0], "agent")


def test_specialist_request_info_is_auto_routed() -> None:
    session = Session()
    response = AgentResponse(messages=[Message(role="assistant", contents=["I need input."])])
    event = SimpleNamespace(
        type="request_info",
        data=HandoffAgentUserRequest(agent_response=response),
        request_id="req-1",
        source_executor_id="scout",
    )
    events = _handle_event(session, event)
    assert not [out for out in events if out.type == "awaiting_user"]
    assert any(
        entry.kind == "agent_note" and "auto-routing" in (entry.summary or "")
        for entry in session.state.trace
    )
    responses = _specialist_nudge(session, "Scout", "req-1")
    assert "req-1" in responses
    assert session.specialist_nudges == 1
    assert session.pending_request_ids == []
