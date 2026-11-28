"""Handoff workflow wiring and framework-event to SSE translation."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

from agent_framework import AgentResponse, AgentResponseUpdate, Message
from agent_framework.orchestrations import HandoffAgentUserRequest, HandoffBuilder

from trip_planner.agents import create_agents, display_name
from trip_planner.config import settings
from trip_planner.events import (
    AgentActive,
    AgentNote,
    AwaitingUser,
    Done,
    ErrorEvent,
    Event,
    Handoff,
    MessageDelta,
    MessageDone,
    StateUpdate,
    Usage,
    one_line,
    sse,
)
from trip_planner.guards import estimate_cost, over_cost_limit, over_turn_limit
from trip_planner.session import Session
from trip_planner.state import Conflict, HandoffRecord


def build_workflow(session: Session, client: Any | None = None):
    agents = create_agents(session, client)
    concierge = agents["concierge"]
    scout = agents["scout"]
    logistics = agents["logistics"]
    budget = agents["budget"]
    itinerary = agents["itinerary"]

    def terminated(conversation: list[Message]) -> bool:
        assistant_messages = sum(
            1
            for message in conversation
            if str(getattr(message, "role", "")).lower() in {"assistant", "model"}
        )
        return (
            session.forced_stop
            or over_turn_limit(session.agent_turns)
            or assistant_messages >= settings.max_total_turns
        )

    workflow = (
        HandoffBuilder(
            name=f"trip_planner_{session.id[:8]}",
            participants=[concierge, scout, logistics, budget, itinerary],
            termination_condition=terminated,
        )
        .with_start_agent(concierge)
        .enable_return_to_previous(False)
        .add_handoff(concierge, [scout, logistics, budget, itinerary])
        .add_handoff(scout, [logistics, concierge])
        .add_handoff(logistics, [budget, concierge])
        .add_handoff(budget, [logistics, itinerary, concierge])
        .add_handoff(itinerary, [budget, scout, concierge])
        .build()
    )
    return workflow


def _flush(session: Session, agent: str | None = None) -> list[Event]:
    events: list[Event] = []
    agents = [agent] if agent else list(session.current_message)
    for name in agents:
        text = session.current_message.pop(name, "")
        session.current_response_id.pop(name, None)
        if not text.strip():
            continue
        if name == "Concierge":
            events.append(MessageDone(text=text))
        else:
            note = one_line(text)
            session.add_trace("agent_note", agent=name, summary=note)
            events.append(AgentNote(agent=name, text=note))
        session.agent_turns += 1
    return events


def _add_usage(session: Session, usage: Any) -> list[Event]:
    if usage is None:
        return []
    tokens_in = int(getattr(usage, "input_token_count", 0) or 0)
    tokens_out = int(getattr(usage, "output_token_count", 0) or 0)
    session.state.usage.tokens_in += tokens_in
    session.state.usage.tokens_out += tokens_out
    session.state.usage.estimated_usd = round(
        session.state.usage.estimated_usd + estimate_cost(tokens_in, tokens_out), 6
    )
    session.state.usage.turns = session.turn_count
    events = [
        Usage(
            tokens_in=session.state.usage.tokens_in,
            tokens_out=session.state.usage.tokens_out,
            estimated_usd=session.state.usage.estimated_usd,
            turns=session.state.usage.turns,
        )
    ]
    if over_cost_limit(session.state.usage.estimated_usd):
        session.forced_stop = True
        events.append(
            ErrorEvent(
                message=(
                    f"Session cost guard reached (${session.state.usage.estimated_usd:.4f} "
                    f"> ${settings.max_usd_per_session:.2f})."
                ),
                retryable=False,
            )
        )
    return events


def _agent_name(value: str | None) -> str:
    if not value:
        return "Concierge"
    return display_name(str(value))


def _handle_event(session: Session, event: Any) -> list[Event]:
    kind = getattr(event, "type", None)
    data = getattr(event, "data", None)
    events: list[Event] = []

    if kind == "handoff_sent":
        source = _agent_name(getattr(data, "source", None))
        target = _agent_name(getattr(data, "target", None))
        events.extend(_flush(session, source))
        count = session.record_handoff(source, target)
        reason = f"Handoff after {session.last_tool}." if session.last_tool else "Handoff requested."
        if count > settings.max_handoffs_between_pair and target != "Concierge":
            session.state.conflicts.append(
                Conflict(
                    type="handoff_loop",
                    message=f"{source} and {target} exceeded the handoff pair limit.",
                    from_agent=source,
                    to_agent="Concierge",
                )
            )
            session.forced_stop = True
            events.append(
                ErrorEvent(
                    message=(
                        f"Handoff loop guard: {source} -> {target} exceeded "
                        f"{settings.max_handoffs_between_pair} rounds. Returning to Concierge."
                    )
                )
            )
            target = "Concierge"
            reason = "Handoff loop guard."
        session.state.handoff_log.append(
            HandoffRecord(
                turn=session.turn_count,
                from_agent=source,
                to_agent=target,
                reason=reason,
                last_tool=session.last_tool,
            )
        )
        session.add_trace(
            "handoff",
            agent=source,
            summary=f"{source} → {target}: {reason}",
        )
        session.active_agent = target
        session.tool_calls_this_turn = 0
        events.append(AgentActive(agent=target, reason=reason))
        events.append(
            Handoff(from_agent=source, to=target, turn=session.turn_count, reason=reason)
        )
        events.append(StateUpdate(state=session.state.model_copy(deep=True)))
        return events

    if kind == "output":
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, AgentResponseUpdate):
                agent = _agent_name(item.author_name or getattr(event, "executor_id", None))
                response_id = getattr(item, "response_id", None) or ""
                text = item.text or ""
                if (
                    session.current_response_id.get(agent, "") != response_id
                    and session.current_message.get(agent)
                ):
                    events.extend(_flush(session, agent))
                session.current_response_id[agent] = response_id
                if text:
                    session.current_message[agent] = (
                        session.current_message.get(agent, "") + text
                    )
                    session.active_agent = agent
                    if agent == "Concierge":
                        events.append(MessageDelta(text=text))
                for content in getattr(item, "contents", []) or []:
                    if getattr(content, "type", None) == "usage":
                        events.extend(_add_usage(session, getattr(content, "usage_details", None)))
            elif isinstance(item, AgentResponse):
                agent = _agent_name(item.author_name or getattr(event, "executor_id", None))
                text = item.text or ""
                if text:
                    session.current_message[agent] = (
                        session.current_message.get(agent, "") + text
                    )
                    session.active_agent = agent
                    if agent == "Concierge":
                        events.append(MessageDelta(text=text))
                events.extend(_flush(session, agent))
                events.extend(_add_usage(session, getattr(item, "usage_details", None)))
            elif isinstance(item, Message):
                agent = _agent_name(item.author_name or getattr(event, "executor_id", None))
                text = item.text or ""
                if text:
                    session.current_message[agent] = (
                        session.current_message.get(agent, "") + text
                    )
                    session.active_agent = agent
                    if agent == "Concierge":
                        events.append(MessageDelta(text=text))
                events.extend(_flush(session, agent))
        return events

    if kind == "request_info":
        if isinstance(data, HandoffAgentUserRequest):
            agent = _agent_name(getattr(event, "source_executor_id", None))
            events.extend(_flush(session, agent))
            if agent != "Concierge":
                session.add_trace(
                    "agent_note",
                    agent=agent,
                    summary="Requested user input; auto-routing to Concierge.",
                )
                return events
            request_id = getattr(event, "request_id", None)
            if request_id:
                session.pending_request_ids.append(request_id)
            prompt = ""
            messages = getattr(getattr(data, "agent_response", None), "messages", []) or []
            if messages:
                prompt = messages[-1].text or ""
            events.append(AwaitingUser(prompt=prompt))
            events.extend(_add_usage(session, getattr(data.agent_response, "usage_details", None)))
        return events

    if kind in {"failed", "error"}:
        details = getattr(event, "details", None)
        message = getattr(details, "message", None) or str(data) or "Workflow failed."
        session.forced_stop = True
        events.append(ErrorEvent(message=message, retryable=False))
        return events

    if kind == "status":
        return []

    return events


def _specialist_nudge(session: Session, source: str, request_id: str | None) -> dict[str, list[Message]]:
    """Return a non-user prompt that makes a specialist hand control back to Concierge."""
    if request_id and session.specialist_nudges < 2:
        session.specialist_nudges += 1
        session.add_trace(
            "agent_note",
            agent=source,
            summary="Requested user input; auto-routing to Concierge.",
        )
        return {
            request_id: HandoffAgentUserRequest.create_response(
                "Do not answer the user. Call the handoff tool to return control to Concierge now."
            )
        }
    session.forced_stop = True
    session.emit(
        ErrorEvent(
            message=f"{source} did not return control to Concierge. Please retry.",
            retryable=True,
        )
    )
    return {}


async def _drive_workflow(session: Session, text: str) -> None:
    try:
        if session.pending_request_ids:
            responses = {
                request_id: HandoffAgentUserRequest.create_response(text)
                for request_id in session.pending_request_ids
            }
            session.pending_request_ids = []
            stream = session.workflow.run(responses=responses, stream=True)
        else:
            stream = session.workflow.run(text, stream=True)
        while True:
            auto_responses: dict[str, list[Message]] = {}
            async for event in stream:
                data = getattr(event, "data", None)
                if getattr(event, "type", None) == "request_info" and isinstance(
                    data, HandoffAgentUserRequest
                ):
                    source = _agent_name(getattr(event, "source_executor_id", None))
                    if source != "Concierge":
                        for out_event in _flush(session, source):
                            session.emit(out_event)
                        for out_event in _add_usage(
                            session, getattr(data.agent_response, "usage_details", None)
                        ):
                            session.emit(out_event)
                        auto_responses.update(
                            _specialist_nudge(session, source, getattr(event, "request_id", None))
                        )
                        if session.forced_stop:
                            break
                        continue
                for out_event in _handle_event(session, event):
                    session.emit(out_event)
                if session.forced_stop:
                    break
            for out_event in _flush(session):
                session.emit(out_event)
            if auto_responses and not session.forced_stop:
                stream = session.workflow.run(responses=auto_responses, stream=True)
                continue
            break
        path = ["Concierge", *[record.to_agent for record in session.state.handoff_log]]
        session.emit(Done(path=path, turns=session.turn_count))
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - boundary
        session.emit(ErrorEvent(message=str(exc), retryable=False))
        session.emit(Done(path=[], turns=session.turn_count))
    finally:
        session.emit(None)


async def _drive_offline(session: Session, text: str) -> None:
    from trip_planner.offline import OfflineConductor

    try:
        async for event in OfflineConductor(session).run(text):
            session.emit(event)
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - boundary
        session.emit(ErrorEvent(message=str(exc), retryable=False))
        session.emit(Done(path=[], turns=session.turn_count))
    finally:
        session.emit(None)


async def run_turn(session: Session, text: str) -> AsyncIterator[dict[str, str]]:
    """Run one user turn and yield SSE payloads as events arrive."""
    session.begin_turn()
    if settings.offline_mode:
        task = asyncio.create_task(_drive_offline(session, text))
    else:
        task = asyncio.create_task(_drive_workflow(session, text))
    try:
        while True:
            event = await session.queue.get()
            if event is None:
                break
            yield sse(event)
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        while not session.queue.empty():
            session.queue.get_nowait()
