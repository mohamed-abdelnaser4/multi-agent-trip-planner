"""Per-session state, event queue and in-memory store."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING

from trip_planner.config import settings
from trip_planner.events import Event, StateUpdate
from trip_planner.providers.mock import MockProviders
from trip_planner.state import TraceEntry, TripState

if TYPE_CHECKING:
    from agent_framework import Workflow


class Session:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex
        self.state = TripState()
        self.providers = MockProviders()
        self.queue: asyncio.Queue[Event | None] = asyncio.Queue()
        self.created_at = time.time()
        self.last_used = time.time()
        self.turn_count = 0
        self.agent_turns = 0
        self.tool_calls_this_turn = 0
        self.pending_request_ids: list[str] = []
        self.specialist_nudges = 0
        self.handoff_counts: dict[tuple[str, str], int] = defaultdict(int)
        self.last_tool: str | None = None
        self.active_agent = "Concierge"
        self.forced_stop = False
        self.lock = asyncio.Lock()
        self._workflow: Workflow | None = None
        self.flight_cache: dict[str, object] = {}
        self.hotel_cache: dict[str, object] = {}
        self.activity_cache: dict[str, object] = {}
        self.current_message: dict[str, str] = {}
        self.current_response_id: dict[str, str] = {}

    @property
    def workflow(self) -> Workflow:
        if self._workflow is None:
            from trip_planner.workflow import build_workflow

            self._workflow = build_workflow(self)
        return self._workflow

    def emit(self, event: Event) -> None:
        self.queue.put_nowait(event)

    def emit_state(self) -> None:
        self.emit(StateUpdate(state=self.state.model_copy(deep=True)))

    def add_trace(
        self,
        kind: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
        summary: str | None = None,
        args: dict | None = None,
        ms: float | None = None,
        error: str | None = None,
    ) -> None:
        self.state.trace.append(
            TraceEntry(
                kind=kind,
                agent=agent,
                tool=tool,
                summary=summary,
                args=args or {},
                ms=ms,
                error=error,
            )
        )
        if len(self.state.trace) > 120:
            self.state.trace = self.state.trace[-120:]

    def begin_turn(self) -> None:
        self.turn_count += 1
        self.tool_calls_this_turn = 0
        self.specialist_nudges = 0
        self.forced_stop = False
        self.last_used = time.time()
        self.state.usage.turns = self.turn_count

    def record_handoff(self, source: str, target: str) -> int:
        key = (source, target)
        self.handoff_counts[key] += 1
        return self.handoff_counts[key]

    def reset(self) -> None:
        self.state = TripState()
        self.turn_count = 0
        self.agent_turns = 0
        self.tool_calls_this_turn = 0
        self.pending_request_ids = []
        self.specialist_nudges = 0
        self.handoff_counts = defaultdict(int)
        self.last_tool = None
        self.active_agent = "Concierge"
        self.forced_stop = False
        self._workflow = None
        self.flight_cache = {}
        self.hotel_cache = {}
        self.activity_cache = {}
        self.current_message = {}
        self.current_response_id = {}
        self.last_used = time.time()

    def expired(self, ttl_seconds: int | None = None) -> bool:
        ttl = ttl_seconds if ttl_seconds is not None else settings.session_ttl_seconds
        return time.time() - self.last_used > ttl


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def create(self) -> Session:
        self.cleanup()
        while len(self._sessions) >= settings.max_sessions:
            oldest = min(self._sessions.values(), key=lambda item: item.last_used)
            self._sessions.pop(oldest.id, None)
        session = Session()
        self._sessions[session.id] = session
        return session

    def get(self, session_id: str) -> Session | None:
        session = self._sessions.get(session_id)
        if session is None:
            return None
        if session.expired():
            self._sessions.pop(session_id, None)
            return None
        session.last_used = time.time()
        return session

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def cleanup(self) -> None:
        expired = [sid for sid, session in self._sessions.items() if session.expired()]
        for sid in expired:
            self._sessions.pop(sid, None)

    def __len__(self) -> int:
        return len(self._sessions)


store = SessionStore()
