"""Deterministic offline conductor.

This is a development/demo fallback used when ``TRIP_PLANNER_OFFLINE=1``. It
drives the same tools and the same handoff graph without calling Azure OpenAI,
so the app can be run and reviewed without cloud credentials. It is clearly
labelled as a simulation in the UI and README.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

from trip_planner.config import settings
from trip_planner.events import (
    AgentActive,
    AgentNote,
    AwaitingUser,
    Done,
    Event,
    Handoff,
    MessageDelta,
    MessageDone,
    StateUpdate,
    Usage,
    one_line,
)
from trip_planner.guards import estimate_cost
from trip_planner.session import Session
from trip_planner.state import Conflict, HandoffRecord
from trip_planner.tools.budgeting import BudgetTools
from trip_planner.tools.itinerary import ItineraryTools
from trip_planner.tools.logistics import LogisticsTools
from trip_planner.tools.requirements import RequirementsTools, normalize_interests
from trip_planner.tools.scouting import ScoutingTools
from trip_planner.tools.util import MONTHS

NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
}


def _find_city(
    world, text: str, *, kind: str, exclude: str | None = None
) -> str | None:
    table = world.origins if kind == "origin" else world.destinations
    lowered = text.lower()
    for item_id, row in table.items():
        if item_id == exclude:
            continue
        name = row["name"].lower()
        if re.search(rf"\b{re.escape(item_id)}\b", lowered) or name in lowered:
            return item_id
    return None


def parse_user_text(text: str, world) -> dict[str, Any]:
    lowered = text.lower()
    parsed: dict[str, Any] = {}

    origin = _find_city(world, text, kind="origin")
    destination = _find_city(world, text, kind="destination", exclude=origin)
    if origin:
        parsed["origin"] = origin
    if destination:
        parsed["destination"] = destination

    iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if iso:
        parsed["start_date"] = iso.group(1)
    else:
        for name, number in MONTHS.items():
            if re.search(rf"\b{name}\b", lowered):
                day_match = re.search(rf"{name}\s+(\d{{1,2}})", lowered)
                if day_match:
                    today = settings.today
                    year = today.year if number >= today.month else today.year + 1
                    try:
                        parsed["start_date"] = date(year, number, int(day_match.group(1))).isoformat()
                    except ValueError:
                        parsed["month"] = name.title()
                else:
                    parsed["month"] = name.title()
                break

    nights = re.search(r"\b(\d+)\s*(?:day|days|night|nights)\b", lowered)
    if nights:
        parsed["nights"] = int(nights.group(1))

    travelers = re.search(r"\bfor\s+(\d+|one|two|three|four|five|six|seven|eight)\b", lowered)
    if travelers:
        value = travelers.group(1)
        parsed["travelers"] = int(value) if value.isdigit() else NUMBER_WORDS[value]
    elif "couple" in lowered:
        parsed["travelers"] = 2
    elif "solo" in lowered:
        parsed["travelers"] = 1

    dollar = re.search(r"\$\s*([\d,]+)", text)
    if dollar:
        parsed["total_budget_usd"] = float(dollar.group(1).replace(",", ""))
    else:
        budget_near = re.search(r"(?:budget|about|around|total)[^\d]{0,12}([\d,]{3,})", lowered)
        if budget_near:
            parsed["total_budget_usd"] = float(budget_near.group(1).replace(",", ""))

    interests = normalize_interests(re.findall(r"[a-z]+", lowered))
    if interests:
        parsed["interests"] = interests

    for pace in ("relaxed", "balanced", "packed"):
        if pace in lowered:
            parsed["pace"] = pace
            break
    if "slow" in lowered or "easy" in lowered:
        parsed.setdefault("pace", "relaxed")

    for weather in ("warm", "mild", "cool", "any"):
        if weather in lowered:
            parsed["weather_pref"] = weather
            break
    if "hot" in lowered:
        parsed.setdefault("weather_pref", "warm")
    if "cold" in lowered:
        parsed.setdefault("weather_pref", "cool")

    return parsed


def is_acknowledgement(text: str) -> bool:
    lowered = text.lower().strip()
    return any(
        phrase in lowered
        for phrase in ("looks good", "sounds good", "go ahead", "perfect", "great", "ok", "okay", "yes")
    )


class OfflineConductor:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.state = session.state
        self.requirements = RequirementsTools(session, "Concierge")
        self.scouting = ScoutingTools(session, "Scout")
        self.logistics = LogisticsTools(session, "Logistics")
        self.budgeting = BudgetTools(session, "Budget")
        self.itinerary = ItineraryTools(session, "Itinerary")
        self.tokens_in = 0
        self.tokens_out = 0
        self.budget_rounds = 0

    def _message(self, agent: str, text: str) -> list[Event]:
        if agent != "Concierge":
            return self._note(agent, text)
        self.tokens_out += max(1, len(text) // 4)
        self.session.active_agent = agent
        return [MessageDelta(text=text), MessageDone(text=text)]

    def _note(self, agent: str, text: str) -> list[Event]:
        self.tokens_out += max(1, len(text) // 4)
        self.session.active_agent = agent
        note = one_line(text)
        self.session.add_trace("agent_note", agent=agent, summary=note)
        return [AgentNote(agent=agent, text=note)]

    def _handoff(self, source: str, target: str, reason: str) -> list[Event]:
        if target == source:
            return []
        count = self.session.record_handoff(source, target)
        if count > settings.max_handoffs_between_pair and target != "Concierge":
            self.state.conflicts.append(
                Conflict(
                    type="handoff_loop",
                    message=f"{source} and {target} handed off more than "
                    f"{settings.max_handoffs_between_pair} times; returning to Concierge.",
                    from_agent=source,
                    to_agent="Concierge",
                )
            )
            target = "Concierge"
            reason = "Handoff loop guard: returning control to Concierge."
        self.state.handoff_log.append(
            HandoffRecord(
                turn=self.session.turn_count,
                from_agent=source,
                to_agent=target,
                reason=reason,
                last_tool=self.session.last_tool,
            )
        )
        self.session.add_trace(
            "handoff",
            agent=source,
            summary=f"{source} → {target}: {reason}",
        )
        self.session.active_agent = target
        self.session.tool_calls_this_turn = 0
        self.tokens_out += max(1, len(reason) // 4)
        return [
            AgentActive(agent=target, reason=reason),
            Handoff(from_agent=source, to=target, turn=self.session.turn_count, reason=reason),
            StateUpdate(state=self.state.model_copy(deep=True)),
        ]

    @staticmethod
    def _handoff_target(events: list[Event]) -> str | None:
        for event in events:
            if isinstance(event, Handoff):
                return event.to
        return None

    def _usage(self) -> list[Event]:
        cost = estimate_cost(self.tokens_in, self.tokens_out)
        self.state.usage.tokens_in += self.tokens_in
        self.state.usage.tokens_out += self.tokens_out
        self.state.usage.estimated_usd = round(
            self.state.usage.estimated_usd + cost, 6
        )
        self.state.usage.turns = self.session.turn_count
        return [
            Usage(
                tokens_in=self.state.usage.tokens_in,
                tokens_out=self.state.usage.tokens_out,
                estimated_usd=self.state.usage.estimated_usd,
                turns=self.state.usage.turns,
            )
        ]

    def _path(self) -> list[str]:
        path = ["Concierge"]
        for record in self.state.handoff_log:
            path.append(record.to_agent)
        return path

    def _done(self) -> list[Event]:
        return [
            *self._usage(),
            Done(path=self._path(), turns=self.session.turn_count),
        ]

    def _ask(self, question: str) -> list[Event]:
        return [
            *self._message("Concierge", question),
            AwaitingUser(prompt=question),
            *self._done(),
        ]

    def _provider_failure(self, agent: str, result: dict[str, Any]) -> tuple[bool, list[Event]]:
        error = result.get("error", "The provider is temporarily unavailable.")
        events = self._handoff(agent, "Concierge", f"Provider failure: {error}")
        events += self._ask(
            "A travel data provider is temporarily unavailable. "
            "Please try again in a moment; I will not invent data."
        )
        return False, events

    async def _scout(self, avoid: set[str] | None = None, source: str = "Concierge") -> tuple[bool, list[Event]]:
        events: list[Event] = []
        events += self._handoff(source, "Scout", "Requirements are complete; shortlist destinations.")
        result = await self.scouting.search_destinations()
        if result.get("error"):
            return self._provider_failure("Scout", result)
        if result.get("conflict"):
            events += self._handoff(
                "Scout", "Concierge", str(result["conflict"].get("message", "Weather conflict"))
            )
            events += self._ask(
                f"{result['conflict'].get('message', 'That weather is not available in that month.')} "
                "Would you like to change the month, the weather preference, or the destination?"
            )
            return False, events
        candidates = result.get("candidates") or []
        if avoid:
            candidates = [item for item in candidates if item["destination_id"] not in avoid]
        if not candidates:
            events += self._handoff("Scout", "Concierge", "No suitable alternative destination.")
            events += self._ask(
                "I could not find another destination that fits those constraints. "
                "Would you like to relax the weather, budget or interests?"
            )
            return False, events
        best = candidates[0]
        events += self._note(
            "Scout",
            f"I shortlisted {len(candidates)} destinations. {best['name']} ({best['country']}) "
            f"is the best fit: {best['weather_band']} in the travel month, "
            f"about {best['flight_duration_min'] // 60}h by air, cost tier {best['cost_tier']}.",
        )
        await self.scouting.select_destination(best["destination_id"])
        events += self._handoff("Scout", "Logistics", f"Selected {best['name']}; find flights and a hotel.")
        return True, events

    async def _logistics(self) -> tuple[bool, list[Event]]:
        events: list[Event] = []
        flights = await self.logistics.search_flights()
        if flights.get("error"):
            return self._provider_failure("Logistics", flights)
        if not flights.get("available"):
            events += self._handoff("Logistics", "Concierge", "Flights unavailable for these dates.")
            events += self._ask(
                "There are no flights available for those dates. Would you like to move the "
                "dates or choose another destination?"
            )
            return False, events
        flight = flights["flights"][0]
        selected = await self.logistics.select_flight(flight["id"])
        if selected.get("error"):
            return self._provider_failure("Logistics", selected)
        events += self._note(
            "Logistics",
            f"I found {flights['total_found']} flight option(s). Selected the "
            f"{flight['fare_class']} fare at ${flight['price_usd']:,.0f} per traveler.",
        )
        hotels = await self.logistics.search_hotels()
        if hotels.get("error"):
            return self._provider_failure("Logistics", hotels)
        if not hotels.get("available"):
            events += self._handoff("Logistics", "Concierge", "All hotels sold out for these dates.")
            events += self._ask(
                "Every hotel is sold out for those dates. Would you like to change the dates?"
            )
            return False, events
        hotel = max(
            hotels["hotels"],
            key=lambda item: (item["rating"], -item["total_price_usd"]),
        )
        selected_hotel = await self.logistics.select_hotel(hotel["id"])
        if selected_hotel.get("error"):
            return self._provider_failure("Logistics", selected_hotel)
        events += self._note(
            "Logistics",
            f"I found {hotels['total_found']} available hotel(s). Selected {hotel['name']} "
            f"({hotel['stars']}★, rating {hotel['rating']}) at ${hotel['nightly_price_usd']:,.0f}/night.",
        )
        events += self._handoff("Logistics", "Budget", "Flight and hotel selected; check the budget.")
        return True, events

    async def _cheaper(self) -> bool:
        changed = False
        if self.state.hotel:
            hotels = await self.logistics.search_hotels()
            current_id = self.state.hotel.id
            cheaper = [
                option
                for option in hotels.get("hotels", [])
                if option["id"] != current_id
                and option["total_price_usd"] < self.state.hotel.total_price_usd
            ]
            if cheaper:
                if self.budget_rounds >= 2:
                    option = min(cheaper, key=lambda item: item["total_price_usd"])
                else:
                    option = max(cheaper, key=lambda item: item["total_price_usd"])
                await self.logistics.select_hotel(option["id"])
                self.state.budget = None
                changed = True
        if not changed and self.state.flight and self.state.flight.fare_class != "saver":
            flights = await self.logistics.search_flights()
            for option in flights.get("flights", []):
                if option["fare_class"] == "saver" and option["price_usd"] < self.state.flight.price_usd:
                    await self.logistics.select_flight(option["id"])
                    changed = True
                    break
        return changed

    async def _budget(self, final: bool = False) -> tuple[str, list[Event]]:
        events: list[Event] = []
        result = await self.budgeting.compute_budget()
        if result.get("error"):
            _, failure_events = self._provider_failure("Budget", result)
            return "error", failure_events
        budget = result["budget"]
        label = "Final total" if final else "Total"
        events += self._note(
            "Budget",
            f"{label} is ${budget['total_usd']:,.0f} against a "
            f"${budget['budget_usd']:,.0f} budget ({budget['status']}).",
        )
        if budget["status"] == "over":
            return "over", events
        return budget["status"], events

    async def _itinerary(self) -> tuple[str, list[Event]]:
        events: list[Event] = []
        events += self._handoff("Budget", "Itinerary", "Budget is acceptable; build the days.")
        activities = await self.itinerary.search_activities()
        if activities.get("error"):
            _, failure_events = self._provider_failure("Itinerary", activities)
            return "error", failure_events
        if not activities.get("suitable"):
            events += self._note(
                "Itinerary",
                f"Only {activities.get('total_found', 0)} suitable activities were found for "
                f"{activities.get('required_for_itinerary', 0)} planned stops.",
            )
            events += self._handoff(
                "Itinerary", "Scout", "Too few suitable activities for this destination."
            )
            return "sparse", events
        validation = await self.itinerary.validate_itinerary()
        if validation.get("error"):
            _, failure_events = self._provider_failure("Itinerary", validation)
            return "error", failure_events
        if not validation.get("valid"):
            events += self._handoff("Itinerary", "Concierge", "The itinerary could not be validated.")
            return "invalid", events
        events += self._note(
            "Itinerary",
            f"Built {len(validation['days'])} day(s) with {validation['stops']} stops; "
            "all opening-hours and time-cap checks pass.",
        )
        events += self._handoff("Itinerary", "Budget", "Itinerary is valid; run the final budget check.")
        return "valid", events

    def _present(self) -> list[Event]:
        state = self.state
        if not (state.destination and state.flight and state.hotel and state.budget):
            return self._ask(
                "I have your requirements. Would you like me to continue planning this trip?"
            )
        lines = [
            f"Here is your simulated plan for {state.destination.name}, {state.destination.country}.",
            (
                f"Flights: {state.flight.fare_class} fare, "
                f"${state.flight.price_usd:,.0f} per traveler "
                f"({state.flight.duration_min // 60}h "
                f"{state.flight.duration_min % 60:02d}m, "
                f"{state.flight.stops} stop(s))."
            ),
            (
                f"Hotel: {state.hotel.name}, {state.hotel.stars}★, "
                f"${state.hotel.nightly_price_usd:,.0f}/night, "
                f"total ${state.hotel.total_price_usd:,.0f}."
            ),
            (
                f"Budget: ${state.budget.total_usd:,.0f} total, "
                f"${state.budget.remaining_usd:,.0f} remaining "
                f"({state.budget.status})."
            ),
        ]
        if state.days:
            stops = sum(len(day.stops) for day in state.days)
            lines.append(f"Itinerary: {len(state.days)} day(s), {stops} stops.")
        lines.append("All flights, hotels, activities and prices are simulated demo data.")
        return [
            *self._message("Concierge", " ".join(lines)),
            *self._done(),
        ]

    async def run(self, text: str) -> AsyncIterator[Event]:
        self.tokens_in += max(1, len(text) // 4)
        yield AgentActive(agent="Concierge", reason="Received the user's message.")
        self.budget_rounds = 0
        lowered = text.lower()
        if re.search(r"\b(book|booking|reserve|payment|pay|visa)\b", lowered):
            self.state.conflicts.append(
                Conflict(
                    type="out_of_scope",
                    message="Real bookings, payments and visa advice are out of scope.",
                    from_agent="Concierge",
                    to_agent="Concierge",
                )
            )
            for event in self._ask(
                "I can plan a simulated itinerary, but I cannot make real bookings, "
                "take payments, or give visa advice. Would you like a simulated plan instead?"
            ):
                yield event
            return
        if "beach" in lowered and "ski" in lowered:
            self.state.conflicts.append(
                Conflict(
                    type="contradictory",
                    message="The request asks for both a beach and ski trip.",
                    from_agent="Concierge",
                    to_agent="Concierge",
                )
            )
            for event in self._ask(
                "A single trip cannot be both a beach holiday and a ski holiday. "
                "Which one should I plan, or should I split them into two trips?"
            ):
                yield event
            return
        events: list[Event] = []
        parsed = parse_user_text(text, self.scouting.providers.world)
        if parsed:
            result = await self.requirements.update_requirements(**parsed)
        else:
            result = await self.requirements.get_trip_summary()
        missing = result.get("missing", [])
        if missing:
            for event in self._ask(
                "I need a few more details before planning: " + ", ".join(missing) + "."
            ):
                yield event
            return

        state = self.state
        if state.days and state.budget and is_acknowledgement(text) and not parsed:
            for event in self._present():
                yield event
            return

        avoided: set[str] = set()
        for _ in range(12):
            if state.destination is None:
                ok, step_events = await self._scout(avoided, source="Scout" if avoided else "Concierge")
                events += step_events
                for event in events:
                    yield event
                events = []
                if not ok:
                    return
                continue
            if state.flight is None or state.hotel is None:
                ok, step_events = await self._logistics()
                events += step_events
                for event in events:
                    yield event
                events = []
                if not ok:
                    return
                continue
            if state.days:
                status, step_events = await self._budget(final=True)
                events += step_events
                for event in events:
                    yield event
                events = []
                if status == "error":
                    return
                if status == "over":
                    events += self._handoff(
                        "Budget", "Concierge", "Final plan is over budget."
                    )
                    for event in events:
                        yield event
                    events = []
                    for event in self._ask(
                        "The final plan is over budget. Would you like to raise the budget, "
                        "change dates, or accept a cheaper hotel?"
                    ):
                        yield event
                    return
                events += self._handoff("Budget", "Concierge", "Final plan is ready to present.")
                for event in events:
                    yield event
                for event in self._present():
                    yield event
                return

            status, step_events = await self._budget()
            events += step_events
            for event in events:
                yield event
            events = []
            if status == "error":
                return
            if status == "over":
                if self.budget_rounds >= 2:
                    events += self._handoff(
                        "Budget",
                        "Concierge",
                        "Two cheaper-option rounds did not fix the overrun.",
                    )
                    for event in events:
                        yield event
                    events = []
                    for event in self._ask(
                        "I could not bring the plan under budget with a cheaper hotel or fare. "
                        "Would you like to raise the budget or change the dates?"
                    ):
                        yield event
                    return
                self.budget_rounds += 1
                handoff_events = self._handoff(
                    "Budget", "Logistics", "Over budget; find a cheaper hotel tier or saver fare."
                )
                events += handoff_events
                for event in events:
                    yield event
                events = []
                if self._handoff_target(handoff_events) == "Concierge":
                    for event in self._ask(
                        "The handoff loop guard returned control to me. "
                        "Would you like to raise the budget or change the dates?"
                    ):
                        yield event
                    return
                fixed = await self._cheaper()
                if fixed:
                    handoff_events = self._handoff(
                        "Logistics", "Budget", "Cheaper option selected; recompute the budget."
                    )
                    for event in handoff_events:
                        yield event
                    if self._handoff_target(handoff_events) == "Concierge":
                        for event in self._ask(
                            "The handoff loop guard returned control to me. "
                            "Would you like to raise the budget or change the dates?"
                        ):
                            yield event
                        return
                    continue
                events += self._handoff(
                    "Budget", "Concierge", "Still over budget after trying cheaper options."
                )
                for event in events:
                    yield event
                events = []
                for event in self._ask(
                    "I could not bring the plan under budget with a cheaper hotel or fare. "
                    "Would you like to raise the budget or change the dates?"
                ):
                    yield event
                return
            outcome, step_events = await self._itinerary()
            for event in step_events:
                yield event
            if outcome == "sparse":
                if state.destination:
                    avoided.add(state.destination.id)
                state.reset_plan()
                continue
            if outcome == "error":
                return
            if outcome == "invalid":
                for event in self._ask(
                    "I could not build a valid itinerary. Would you like to try another destination?"
                ):
                    yield event
                return
            continue

        for event in self._present():
            yield event
