"""Base class for session-bound agent tools."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from trip_planner.events import ToolCall, ToolResult
from trip_planner.providers.base import ProviderError
from trip_planner.session import Session
from trip_planner.state import TraceEntry
from trip_planner.tools.util import truncate


class ToolBox:
    """Every tool call is traced and emitted as an SSE event."""

    def __init__(self, session: Session, agent_name: str) -> None:
        self.session = session
        self.agent_name = agent_name
        self.state = session.state
        self.providers = session.providers

    async def _run(
        self, tool: str, args: dict[str, Any], operation: Callable[[], Awaitable[Any]]
    ) -> Any:
        from trip_planner import guards

        if guards.tool_call_limit_reached(self.session.tool_calls_this_turn):
            message = "Tool call limit reached for this turn."
            self.session.emit(
                ToolResult(
                    agent=self.agent_name,
                    tool=tool,
                    summary=message,
                    error=message,
                )
            )
            return {"error": message, "retryable": False}

        self.session.tool_calls_this_turn += 1
        self.session.last_tool = tool
        self.session.emit(ToolCall(agent=self.agent_name, tool=tool, args=args))
        self._trace("tool_call", tool=tool, args=args)
        started = time.perf_counter()
        error: str | None = None
        try:
            result = await operation()
        except ProviderError as exc:
            result = exc.to_dict()
            error = exc.message
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive boundary
            result = {"error": str(exc), "retryable": False}
            error = str(exc)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        summary = self._summary(result)
        self.session.emit(
            ToolResult(
                agent=self.agent_name,
                tool=tool,
                summary=summary,
                ms=elapsed,
                error=error,
            )
        )
        self._trace("tool_result", tool=tool, summary=summary, ms=elapsed, error=error)
        self.session.emit_state()
        return result

    def _trace(
        self,
        kind: str,
        *,
        tool: str,
        args: dict | None = None,
        summary: str | None = None,
        ms: float | None = None,
        error: str | None = None,
    ) -> None:
        self.session.state.trace.append(
            TraceEntry(
                kind=kind,
                agent=self.agent_name,
                tool=tool,
                args=args or {},
                summary=summary,
                ms=ms,
                error=error,
            )
        )
        if len(self.session.state.trace) > 120:
            self.session.state.trace = self.session.state.trace[-120:]

    @staticmethod
    def _summary(result: Any) -> str:
        try:
            text = json.dumps(result, default=str)
        except Exception:  # noqa: BLE001
            text = str(result)
        return truncate(text, 280)
