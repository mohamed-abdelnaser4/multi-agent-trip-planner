"""Agent instructions and per-session agent construction."""

from __future__ import annotations

from typing import Any

from agent_framework import Agent, BaseChatClient
from agent_framework.openai import OpenAIChatClient
from azure.identity import DefaultAzureCredential

from trip_planner.config import settings
from trip_planner.session import Session
from trip_planner.tools.budgeting import BudgetTools
from trip_planner.tools.itinerary import ItineraryTools
from trip_planner.tools.logistics import LogisticsTools
from trip_planner.tools.requirements import RequirementsTools
from trip_planner.tools.scouting import ScoutingTools

CONCIERGE_INSTRUCTIONS = """You are the Concierge, the only agent who talks to the user.

Tools you own: update_requirements, get_trip_summary.
Rules:
- Gather the trip basics: origin, nights, travelers, and total budget in USD. Ask only for
  what is missing. If the user gives a start date or month, use it; otherwise the tools default
  to the 10th of next month. Interests, pace, and weather preference are optional: use the
  stated values and let the tools apply neutral defaults when absent.
- Call update_requirements with every field the user stated, then get_trip_summary.
- When nothing is missing, hand off to Scout.
- If a specialist reports a conflict (weather, sold out, over budget, too few activities),
  explain it plainly and negotiate a trade-off with the user. Update the requirements after
  the user agrees, then hand off to the right specialist.
- Decline real bookings, payments and visa advice: this is a simulated planner.
- Never invent flights, hotels, activities or prices. Only mention items in tool results.
- Never do arithmetic or scheduling yourself; call a tool.
- When the plan is complete, present a concise summary and state the budget status.
- You are the only agent who may produce user-facing prose. Specialist notes are internal
  and are never shown in the chat.
"""

SCOUT_INSTRUCTIONS = """You are Scout, a destination specialist.

Tools you own: search_destinations, get_climate, select_destination.
Rules:
- Call search_destinations using the requirements.
- If the result contains a conflict, hand off to Concierge.
- Otherwise recommend the top candidate, call select_destination, and hand off to Logistics.
- Never ask the user questions and never produce user-facing prose. At most one short
  internal note is allowed; it is shown only in the trace.
- Before you finish, are blocked, or would otherwise wait for input, hand off to Concierge.
- Never invent destinations or prices.
"""

LOGISTICS_INSTRUCTIONS = """You are Logistics, a flights and hotels specialist.

Tools you own: search_flights, search_hotels, select_flight, select_hotel.
Rules:
- Search flights for the trip, then select an available option (prefer the saver fare).
- Search hotels, then select an available option (prefer a good rating within budget).
- If flights or hotels are unavailable or sold out, hand off to Concierge so the user can change dates.
- After selecting both a flight and a hotel, hand off to Budget.
- If Budget sends you back asking for a cheaper option, pick a cheaper hotel tier or saver fare.
  Do this for at most 2 rounds, then hand off to Concierge.
- Never ask the user questions and never produce user-facing prose. At most one short
  internal note is allowed; it is shown only in the trace.
- Before you finish, are blocked, or would otherwise wait for input, hand off to Concierge.
- Never invent availability.
"""

BUDGET_INSTRUCTIONS = """You are Budget, the money specialist.

Tools you own: compute_budget, get_trip_summary.
Rules:
- Call compute_budget. Never compute totals yourself.
- If status is over and this is round 1 or 2, hand off to Logistics with a specific ask:
  the overrun amount and a cheaper hotel tier or saver fare request.
- After 2 rounds, hand off to Concierge with the conflict.
- If status is ok or tight, hand off to Itinerary.
- After the itinerary has been validated and Budget runs again, hand off to Concierge.
- Never ask the user questions and never produce user-facing prose. At most one short
  internal note is allowed; it is shown only in the trace.
- Before you finish, are blocked, or would otherwise wait for input, hand off to Concierge.
"""

ITINERARY_INSTRUCTIONS = """You are Itinerary, the day-by-day planner.

Tools you own: search_activities, add_activity, remove_activity, validate_itinerary.
Rules:
- Search activities for the selected destination and the user's interests.
- If there are too few suitable activities, hand off to Scout.
- Otherwise call validate_itinerary to build and validate the days.
- If validation fails for a fixable reason, adjust activities and validate again.
- If the itinerary is valid, hand off to Budget for the final check.
- Never ask the user questions and never produce user-facing prose. At most one short
  internal note is allowed; it is shown only in the trace.
- Before you finish, are blocked, or would otherwise wait for input, hand off to Concierge.
- Never schedule times yourself; the tool does it.
"""

DISPLAY_NAMES = {
    "concierge": "Concierge",
    "scout": "Scout",
    "logistics": "Logistics",
    "budget": "Budget",
    "itinerary": "Itinerary",
}


def display_name(agent_id: str) -> str:
    return DISPLAY_NAMES.get(agent_id, agent_id)


def create_chat_client() -> BaseChatClient:
    if settings.offline_mode:
        raise RuntimeError(
            "Offline mode uses the deterministic conductor in offline.py and does not "
            "build Azure agents."
        )
    if not settings.azure_openai_endpoint:
        raise RuntimeError(
            "AZURE_OPENAI_ENDPOINT is not set. Copy .env.example to .env, or set "
            "TRIP_PLANNER_OFFLINE=1 for the deterministic offline demo."
        )
    common: dict[str, Any] = {
        "model": settings.azure_openai_deployment,
        "azure_endpoint": settings.azure_openai_endpoint,
        "api_version": settings.azure_openai_api_version,
    }
    if settings.azure_openai_api_key:
        return OpenAIChatClient(**common, api_key=settings.azure_openai_api_key)
    return OpenAIChatClient(
        **common, credential=DefaultAzureCredential(exclude_interactive_browser_credential=True)
    )


def _agent(
    client: BaseChatClient,
    *,
    agent_id: str,
    instructions: str,
    tools: list[Any],
) -> Agent:
    return client.as_agent(
        id=agent_id,
        name=display_name(agent_id),
        description=instructions.splitlines()[0],
        instructions=instructions,
        tools=tools,
        default_options={
            "temperature": settings.temperature,
            "max_tokens": 1200,
            "reasoning": {"effort": "medium"},
        },
        require_per_service_call_history_persistence=True,
    )


def create_agents(session: Session, client: BaseChatClient | None = None) -> dict[str, Agent]:
    client = client or create_chat_client()
    requirements = RequirementsTools(session, "Concierge")
    scouting = ScoutingTools(session, "Scout")
    logistics = LogisticsTools(session, "Logistics")
    budgeting = BudgetTools(session, "Budget")
    itinerary = ItineraryTools(session, "Itinerary")

    return {
        "concierge": _agent(
            client,
            agent_id="concierge",
            instructions=CONCIERGE_INSTRUCTIONS,
            tools=[requirements.update_requirements, requirements.get_trip_summary],
        ),
        "scout": _agent(
            client,
            agent_id="scout",
            instructions=SCOUT_INSTRUCTIONS,
            tools=[
                scouting.search_destinations,
                scouting.get_climate,
                scouting.select_destination,
            ],
        ),
        "logistics": _agent(
            client,
            agent_id="logistics",
            instructions=LOGISTICS_INSTRUCTIONS,
            tools=[
                logistics.search_flights,
                logistics.search_hotels,
                logistics.select_flight,
                logistics.select_hotel,
            ],
        ),
        "budget": _agent(
            client,
            agent_id="budget",
            instructions=BUDGET_INSTRUCTIONS,
            tools=[budgeting.compute_budget, budgeting.get_trip_summary],
        ),
        "itinerary": _agent(
            client,
            agent_id="itinerary",
            instructions=ITINERARY_INSTRUCTIONS,
            tools=[
                itinerary.search_activities,
                itinerary.add_activity,
                itinerary.remove_activity,
                itinerary.validate_itinerary,
            ],
        ),
    }
