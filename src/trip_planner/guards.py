"""Cost and safety guards."""

from __future__ import annotations

from trip_planner.config import settings

# GPT-6 Luna Global Standard rates, USD per 1M tokens; cached input is not modeled.
INPUT_USD_PER_MILLION = 0.10
OUTPUT_USD_PER_MILLION = 0.50
LONG_CONTEXT_INPUT_THRESHOLD = 272_000
LONG_CONTEXT_INPUT_USD_PER_MILLION = 0.20
LONG_CONTEXT_OUTPUT_USD_PER_MILLION = 0.75


def estimate_cost(tokens_in: int, tokens_out: int) -> float:
    if tokens_in > LONG_CONTEXT_INPUT_THRESHOLD:
        input_rate = LONG_CONTEXT_INPUT_USD_PER_MILLION
        output_rate = LONG_CONTEXT_OUTPUT_USD_PER_MILLION
    else:
        input_rate = INPUT_USD_PER_MILLION
        output_rate = OUTPUT_USD_PER_MILLION
    return round(
        tokens_in / 1_000_000 * input_rate + tokens_out / 1_000_000 * output_rate,
        6,
    )


def over_turn_limit(turns: int) -> bool:
    return turns > settings.max_total_turns


def over_cost_limit(estimated_usd: float) -> bool:
    return estimated_usd > settings.max_usd_per_session


def handoff_pair_limit_reached(count: int) -> bool:
    return count > settings.max_handoffs_between_pair


def tool_call_limit_reached(count: int) -> bool:
    return count > settings.max_tool_calls_per_turn
