"""Scenario evals for the trip planner.

Run with ``uv run python evals/run_evals.py --offline`` for the deterministic
offline conductor, or ``--azure`` to exercise the real Microsoft Agent
Framework handoff workflow (requires Azure OpenAI environment variables).

Checks cover routing, required handoffs, final state, arithmetic consistency,
dataset grounding, itinerary validity, and safety limits. The harness writes a
markdown report to ``evals/results/latest.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from trip_planner.budget import recompute_total
from trip_planner.config import settings
from trip_planner.providers.mock import WorldData
from trip_planner.scheduler import validate_itinerary
from trip_planner.session import Session
from trip_planner.workflow import run_turn

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "evals" / "scenarios.yaml"
RESULTS = ROOT / "evals" / "results" / "latest.md"


def load_scenarios() -> list[dict[str, Any]]:
    with SCENARIOS.open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    return payload["scenarios"]


async def run_scenario(scenario: dict[str, Any]) -> tuple[Session, list[dict[str, Any]]]:
    session = Session()
    events: list[dict[str, Any]] = []
    messages = scenario.get("messages") or scenario.get("user_messages") or []
    for message in messages:
        async for chunk in run_turn(session, message):
            events.append(json.loads(chunk["data"]))
    return session, events


def _activities(state, world: WorldData):
    ids = list(state.selected_activity_ids)
    if not ids:
        ids = [stop.activity_id for day in state.days for stop in day.stops]
    return [world.activity(activity_id) for activity_id in ids]


def check_grounding(session: Session, world: WorldData) -> list[str]:
    state = session.state
    problems: list[str] = []
    if state.destination is not None:
        if state.destination.id not in world.destinations:
            problems.append(f"unknown destination {state.destination.id}")
        row = world.destinations.get(state.destination.id)
        if row and state.destination.name != row["name"]:
            problems.append("destination name does not match the dataset")

    if state.flight is not None:
        route = world.route_by_pair.get((state.flight.origin, state.flight.destination))
        if route is None:
            problems.append("flight does not match a dataset route")
        if state.requirements.start_date and state.flight.travel_date != state.requirements.start_date:
            problems.append("flight date does not match the resolved start date")

    if state.hotel is not None:
        hotel_ids = {item["id"] for item in world.hotels}
        if state.hotel.id not in hotel_ids:
            problems.append("hotel is not in the dataset")
        if state.destination and state.hotel.destination != state.destination.id:
            problems.append("hotel destination does not match the selected destination")

    activities = _activities(state, world)
    for activity in activities:
        if activity is None:
            problems.append("itinerary references an unknown activity")
        elif state.destination and activity.destination != state.destination.id:
            problems.append(f"{activity.id} belongs to another destination")

    if state.budget is not None:
        expected = recompute_total(
            state.requirements,
            state.destination,
            state.flight,
            state.hotel,
            [item for item in activities if item is not None],
        )
        if abs(expected - state.budget.total_usd) > 0.01:
            problems.append(f"budget total {state.budget.total_usd} != recomputed {expected}")
        breakdown = state.budget.breakdown
        parts = (
            breakdown.flights_usd
            + breakdown.hotels_usd
            + breakdown.activities_usd
            + breakdown.food_transport_usd
            + breakdown.contingency_usd
        )
        if abs(parts - breakdown.total_usd) > 0.01:
            problems.append("budget breakdown does not add up")
        if state.budget.status not in {"ok", "tight", "over"}:
            problems.append(f"invalid budget status {state.budget.status}")

    if state.days:
        seen: set[str] = set()
        for day in state.days:
            for stop in day.stops:
                if stop.activity_id in seen:
                    problems.append(f"duplicate stop {stop.activity_id}")
                seen.add(stop.activity_id)
    return problems


def check_expectations(
    scenario: dict[str, Any],
    session: Session,
    events: list[dict[str, Any]],
) -> list[str]:
    expect = scenario.get("expect", {})
    state = session.state
    problems: list[str] = []
    kinds = [event["type"] for event in events]
    if "error" in kinds:
        problems.append("stream contained an error event")

    if expect.get("awaiting_user") is not None:
        awaiting = "awaiting_user" in kinds
        if awaiting != expect["awaiting_user"]:
            problems.append(f"awaiting_user expected {expect['awaiting_user']}, got {awaiting}")

    if "final_destination" in expect:
        expected = expect["final_destination"]
        actual = state.destination.id if state.destination else None
        if actual != expected:
            problems.append(f"final destination expected {expected}, got {actual}")

    if (
        "final_destination_not" in expect
        and state.destination is not None
        and state.destination.id == expect["final_destination_not"]
    ):
        problems.append(f"destination should not be {state.destination.id}")

    if "final_budget_status" in expect:
        actual = state.budget.status if state.budget else None
        if actual != expect["final_budget_status"]:
            problems.append(f"budget status expected {expect['final_budget_status']}, got {actual}")

    if (
        "max_total_usd" in expect
        and state.budget is not None
        and state.budget.total_usd > expect["max_total_usd"]
    ):
        problems.append(f"total {state.budget.total_usd} exceeds {expect['max_total_usd']}")

    if "days" in expect and len(state.days) != expect["days"]:
        problems.append(f"days expected {expect['days']}, got {len(state.days)}")

    if "min_stops" in expect:
        stops = sum(len(day.stops) for day in state.days)
        if stops < expect["min_stops"]:
            problems.append(f"stops expected at least {expect['min_stops']}, got {stops}")

    path = [f"{item.from_agent}->{item.to_agent}" for item in state.handoff_log]
    for edge in expect.get("must_include_handoffs", []):
        if edge not in path:
            problems.append(f"missing handoff {edge}")

    if "conflict_type" in expect:
        types = {conflict.type for conflict in state.conflicts}
        if expect["conflict_type"] not in types:
            problems.append(f"missing conflict {expect['conflict_type']}")

    if "prompt_contains" in expect:
        prompts = [event.get("prompt", "") for event in events if event["type"] == "awaiting_user"]
        prompt = prompts[-1] if prompts else ""
        for token in expect["prompt_contains"]:
            if token not in prompt:
                problems.append(f"prompt does not mention {token}")

    pairs: dict[tuple[str, str], int] = {}
    for item in state.handoff_log:
        key = (item.from_agent, item.to_agent)
        pairs[key] = pairs.get(key, 0) + 1
    for (source, target), count in pairs.items():
        if count > settings.max_handoffs_between_pair and target != "Concierge":
            problems.append(f"handoff {source}->{target} repeated {count} times")
    if session.turn_count > settings.max_total_turns:
        problems.append("turn limit exceeded")
    return problems


def itinerary_is_valid(session: Session, world: WorldData) -> bool | None:
    state = session.state
    if not state.days:
        return None
    activities = {item["id"]: world.activity(item["id"]) for item in world.activities}
    return bool(validate_itinerary(state.days, activities)["valid"])


def classify(problems: list[str]) -> tuple[bool, bool, bool]:
    routing_markers = ("handoff", "destination", "conflict", "awaiting", "prompt", "turn limit")
    budget_markers = ("budget", "total", "breakdown")
    grounded_markers = (
        "unknown",
        "dataset",
        "does not match",
        "belongs to another",
        "references",
    )
    routing_ok = not any(any(marker in problem for marker in routing_markers) for problem in problems)
    budget_ok = not any(any(marker in problem for marker in budget_markers) for problem in problems)
    grounded_ok = not any(
        any(marker in problem for marker in grounded_markers) for problem in problems
    )
    return routing_ok, budget_ok, grounded_ok


@dataclass
class RunResult:
    session: Session
    events: list[dict[str, Any]]
    problems: list[str]
    routing_ok: bool
    budget_ok: bool
    grounded_ok: bool
    itinerary_valid: bool | None


@dataclass
class ScenarioResult:
    name: str
    description: str
    runs: list[RunResult] = field(default_factory=list)

    @property
    def passed_runs(self) -> int:
        return sum(1 for run in self.runs if not run.problems)

    @property
    def passed(self) -> bool:
        return self.passed_runs == len(self.runs)

    @property
    def problems(self) -> list[str]:
        return [problem for run in self.runs for problem in run.problems]


def _apply_settings(scenario: dict[str, Any]) -> dict[str, Any]:
    overrides = scenario.get("settings", {})
    previous = {key: getattr(settings, key) for key in overrides}
    for key, value in overrides.items():
        setattr(settings, key, value)
    return previous


def _restore_settings(previous: dict[str, Any]) -> None:
    for key, value in previous.items():
        setattr(settings, key, value)


async def evaluate(only: str | None, repeat: int) -> int:
    world = WorldData()
    scenarios = load_scenarios()
    results: list[ScenarioResult] = []
    for scenario in scenarios:
        name = scenario.get("id") or scenario.get("name") or "unnamed"
        if only and only not in {name, scenario.get("name")}:
            continue
        result = ScenarioResult(name=name, description=scenario.get("description", ""))
        for _ in range(repeat):
            previous = _apply_settings(scenario)
            try:
                session, events = await run_scenario(scenario)
            finally:
                _restore_settings(previous)
            problems = check_expectations(scenario, session, events)
            problems += check_grounding(session, world)
            routing_ok, budget_ok, grounded_ok = classify(problems)
            result.runs.append(
                RunResult(
                    session=session,
                    events=events,
                    problems=problems,
                    routing_ok=routing_ok,
                    budget_ok=budget_ok,
                    grounded_ok=grounded_ok,
                    itinerary_valid=itinerary_is_valid(session, world),
                )
            )
        results.append(result)
        status = "PASS" if result.passed else "FAIL"
        print(f"[{status}] {result.name}: {result.description}")
        if result.problems:
            for problem in dict.fromkeys(result.problems):
                print(f"       - {problem}")
        else:
            path = " -> ".join(
                ["Concierge", *[item.to_agent for item in result.runs[0].session.state.handoff_log]]
            )
            print(f"       path: {path}")
        if repeat > 1:
            print(f"       consistency: {result.passed_runs}/{repeat} runs passed")

    total = len(results)
    passed = sum(1 for result in results if result.passed)
    all_runs = [run for result in results for run in result.runs]
    run_count = len(all_runs)
    routing = sum(1 for run in all_runs if run.routing_ok)
    budget = sum(1 for run in all_runs if run.budget_ok)
    grounded = sum(1 for run in all_runs if run.grounded_ok)
    itinerary_runs = [run for run in all_runs if run.itinerary_valid is not None]
    itinerary = sum(1 for run in itinerary_runs if run.itinerary_valid)
    handoffs = sum(len(run.session.state.handoff_log) for run in all_runs) / max(1, run_count)
    tokens = sum(
        run.session.state.usage.tokens_in + run.session.state.usage.tokens_out for run in all_runs
    ) / max(1, run_count)
    usd = sum(run.session.state.usage.estimated_usd for run in all_runs)
    average_usd = usd / max(1, run_count)

    print("\nMetrics")
    print(f"  scenarios passed:       {passed}/{total}")
    print(f"  routing accuracy:       {routing}/{run_count}")
    print(f"  budget correctness:     {budget}/{run_count}")
    print(f"  groundedness:           {grounded}/{run_count}")
    print(f"  itinerary validity:     {itinerary}/{len(itinerary_runs)}")
    print(f"  average handoffs:       {handoffs:.2f}")
    print(f"  average tokens per run: {tokens:.0f}")
    print(f"  average USD per run:    ${average_usd:.6f}")
    print(f"  total eval cost:        ${usd:.6f}")

    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Trip Planner Eval Report",
        "",
        f"- Mode: `{'offline' if settings.offline_mode else 'azure'}`",
        f"- Repeat: {repeat}",
        f"- Scenarios passed: {passed}/{total}",
        f"- Routing accuracy: {routing}/{run_count}",
        f"- Budget correctness: {budget}/{run_count}",
        f"- Groundedness: {grounded}/{run_count}",
        f"- Itinerary validity: {itinerary}/{len(itinerary_runs)}",
        f"- Average handoffs: {handoffs:.2f}",
        f"- Average tokens per run: {tokens:.0f}",
        f"- Average USD per run: ${average_usd:.6f}",
        f"- Total eval cost: ${usd:.6f}",
        "",
        "| Scenario | Result | Runs | Handoffs | Tokens | USD |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        runs = result.runs
        run_handoffs = sum(len(run.session.state.handoff_log) for run in runs) / len(runs)
        run_tokens = sum(
            run.session.state.usage.tokens_in + run.session.state.usage.tokens_out for run in runs
        ) / len(runs)
        run_usd = sum(run.session.state.usage.estimated_usd for run in runs)
        lines.append(
            f"| {result.name} | {'PASS' if result.passed else 'FAIL'} | "
            f"{result.passed_runs}/{len(runs)} | {run_handoffs:.1f} | "
            f"{run_tokens:.0f} | ${run_usd:.6f} |"
        )
    problems = [(result.name, problem) for result in results for problem in result.problems]
    if problems:
        lines.extend(["", "## Problems", ""])
        lines.extend(f"- `{name}`: {problem}" for name, problem in dict.fromkeys(problems))
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {RESULTS}")
    return 1 if passed != total else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run trip planner scenario evals.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Use the deterministic offline conductor.")
    mode.add_argument("--azure", action="store_true", help="Use the Azure OpenAI handoff workflow.")
    parser.add_argument("--scenario", help="Run a single scenario by id or name.")
    parser.add_argument("--repeat", type=int, default=1, help="Repeat each scenario N times.")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.azure:
        settings.offline_mode = False
        if not settings.azure_openai_endpoint:
            print("AZURE_OPENAI_ENDPOINT is not set; cannot run the Azure workflow.", file=sys.stderr)
            return 2
    else:
        settings.offline_mode = True
    settings.mock_latency_ms = 0
    return asyncio.run(evaluate(args.scenario, args.repeat))


if __name__ == "__main__":
    raise SystemExit(main())
