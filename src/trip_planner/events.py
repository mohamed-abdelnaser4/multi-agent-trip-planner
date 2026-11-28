"""SSE event schemas shared by the backend and the browser."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from trip_planner.state import TripState


class Event(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class AgentActive(Event):
    type: Literal["agent_active"] = "agent_active"
    agent: str
    reason: str = ""


class MessageDelta(Event):
    type: Literal["message_delta"] = "message_delta"
    text: str


class MessageDone(Event):
    type: Literal["message_done"] = "message_done"
    text: str


class AgentNote(Event):
    type: Literal["agent_note"] = "agent_note"
    agent: str
    text: str


class Handoff(Event):
    type: Literal["handoff"] = "handoff"
    from_agent: str = Field(alias="from")
    to: str
    turn: int
    reason: str = ""


class ToolCall(Event):
    type: Literal["tool_call"] = "tool_call"
    agent: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class ToolResult(Event):
    type: Literal["tool_result"] = "tool_result"
    agent: str
    tool: str
    summary: str = ""
    ms: float | None = None
    error: str | None = None


class StateUpdate(Event):
    type: Literal["state_update"] = "state_update"
    state: TripState


class AwaitingUser(Event):
    type: Literal["awaiting_user"] = "awaiting_user"
    prompt: str = ""


class Usage(Event):
    type: Literal["usage"] = "usage"
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_usd: float = 0.0
    turns: int = 0


class ErrorEvent(Event):
    type: Literal["error"] = "error"
    message: str
    retryable: bool = False


class Done(Event):
    type: Literal["done"] = "done"
    path: list[str] = Field(default_factory=list)
    turns: int = 0


def one_line(text: str, limit: int = 240) -> str:
    """Collapse a specialist response into a single short internal note."""
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1].rstrip() + "…"


def sse(event: Event) -> dict[str, str]:
    """Convert an event model into an sse-starlette payload."""
    payload = event.model_dump(mode="json", by_alias=True)
    return {"event": event.type, "data": json.dumps(payload, default=str)}


def state_event(state: TripState) -> StateUpdate:
    return StateUpdate(state=state)
