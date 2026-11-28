# Implementation decisions

This file records assumptions, deviations, and framework details that are useful
when reviewing or extending the project.

## Framework and orchestration

- **Microsoft Agent Framework only.** The real workflow uses
  `agent_framework.orchestrations.HandoffBuilder`, five `Agent` participants, and
  `HandoffAgentUserRequest` for follow-up user turns. No Semantic Kernel, AutoGen,
  LangChain, or RAG is used.
- **Graph.** `Concierge` is the start agent. Handoffs:
  `Concierge -> Scout/Logistics/Budget/Itinerary`,
  `Scout -> Logistics/Concierge`,
  `Logistics -> Budget/Concierge`,
  `Budget -> Logistics/Itinerary/Concierge`,
  `Itinerary -> Budget/Scout/Concierge`.
  `enable_return_to_previous(False)` keeps routing explicit.
- **Only Concierge speaks to the user.** Specialists produce no user-facing prose.
  They may emit one short internal note, which becomes an `agent_note` SSE event and
  a trace entry, never a chat bubble. The Concierge is the only source of
  `message_delta` / `message_done`.
- **Specialist handoff safety net.** In the installed `agent-framework` version,
  `request_info` is emitted by the agent that did **not** hand off, and
  `source_executor_id` identifies that agent. If a specialist requests user input,
  `_drive_workflow` suppresses the request, flushes its text as an internal note,
  and auto-responds with a non-user instruction to hand off to Concierge. Two
  nudges are allowed per turn; after that the turn stops with a retryable error.
  Handoff rules and specialist instructions also require returning to Concierge
  when finished or blocked.
- **State is not stored in chat history.** Tools read/write `TripState`; the model
  receives compact JSON tool results. The GUI renders `state_update` events.
- **Framework event translation.** `workflow.py` maps `handoff_sent`, `output`
  (`AgentResponseUpdate`/`AgentResponse`/`Message`), `request_info`, `failed`,
  `error`, and `status` into the app's SSE schemas. Token usage is read from
  `UsageDetails.input_token_count` / `output_token_count`.
- **Tool calls are bound methods** on per-session tool boxes, so every tool call
  writes to that session's state and emits `tool_call`/`tool_result` trace events.

## Offline mode

The project can run without Azure via `TRIP_PLANNER_OFFLINE=1`. The offline path is
a deterministic **conductor** (`offline.py`), not a scripted LLM chat client. It
calls the same tools and produces the same event types and handoff graph. This is a
deliberate deviation from a pure LLM demo so the app can be reviewed, tested, and
run in CI without credentials. It is labelled as simulated in the UI and README.

Consequences:

- Offline routing is rule-based and should not be treated as evidence that the LLM
  agents route correctly.
- The Azure path is implemented but unverified in this environment because no
  `AZURE_OPENAI_ENDPOINT` or credentials were available.

## Requirements and defaults

The spec lists origin, date/month, nights, travelers, budget, interests, pace, and
weather as requirements. The provided eval scenarios (for example the budget
conflict conversation) omit date, interests, pace, and weather, so the app treats
them as optional:

- **Required:** origin, nights, travelers, total budget.
- **Optional:** start date/month (defaults to the 10th of next month), interests
  (no category filter), pace (balanced), weather preference (any).

`missing_requirements` therefore asks only for the core four. `resolve_start_date`
defaults to next month so a destination-only request can proceed. The Concierge
instructions were updated to match.

## Extra state fields

- `Requirements.destination_preference` records a named destination. Scout gives it
  `fit_score = 1.0` and puts it first when it is viable, so Budget can surface an
  overrun instead of silently substituting a cheaper city.
- `TripState.trace` stores compact tool/handoff/error entries for the GUI trace
  drawer and debugging.
- `DayStop.lat`/`lon` support map markers.

These are additive to the spec and do not change the public event contract.

## Destination selection and sparse itineraries

- Scout filters destinations by weather and activity-category coverage, then scores
  weather fit, cost fit, interest coverage, and flight time.
- A named destination is kept even when it is not weather-ideal, so the conflict is
  visible and negotiable rather than hidden by substitution. A named destination
  whose weather band contradicts an explicit warm/cool preference produces a
  `weather` conflict and returns to Concierge.
- Itinerary uses the requested interest filter, but fills from all destination
  activities when the filtered set is short. It marks a destination sparse only if
  fewer than 35% of required stops match the interests, or fewer than the required
  number of activities exist at all. This lets large cities with broad options
  proceed while small towns still trigger `Itinerary -> Scout`.
- The offline conductor tracks all destinations already rejected for sparsity in a
  turn, so it does not ping-pong back to the same town.

## Provider failures and out-of-scope requests

- Mock providers inject structured `ProviderError` results when
  `MOCK_FAILURE_RATE > 0`. The offline conductor detects tool-level `error`
  results, hands back to Concierge, and asks the user to retry. It never invents
  flights, hotels, or activities to fill the gap.
- The offline conductor declines real bookings, payments, and visa advice with an
  `out_of_scope` conflict. The Concierge instructions contain the same rule for the
  LLM path.
- The offline conductor detects a beach-plus-ski request as a `contradictory`
  conflict and asks the user to choose one or split the trip. The LLM path relies
  on the Concierge instructions rather than a deterministic keyword check.

## Budget and tool-call guards

- Budget math is pure Python in `budget.py` with a 10% contingency. Status is `ok`
  at or below 90% of budget, `tight` up to 100%, and `over` above 100%.
- Before the itinerary exists, Budget estimates activities from the top-rated
  matching options. After validation it recomputes from selected activities.
- The per-turn tool-call cap resets on each handoff, so it applies per agent turn
  rather than across the whole user request. This keeps the 12-call guard useful
  without breaking the full Concierge -> ... -> Concierge pipeline.
- Budget gets at most two cheaper-option rounds. The first round asks Logistics for
  a moderately cheaper hotel; the second asks for the cheapest available. After
  that it returns to Concierge. If the pair guard redirects a handoff, the
  conductor stops the budget loop and asks the user instead of continuing.
- Handoff pairs are counted per session; exceeding the limit redirects to Concierge
  and records a `handoff_loop` conflict.

## Data and events

- `scripts/generate_mock_data.py` is seeded and deterministic. Tests regenerate the
  dataset and assert the file hashes are unchanged.
- Events are generated once for 2026 but treated as recurring annual windows by
  `event_for_date`, so a March request in any year can trigger the Rome spring
  festival and its sold-out hotel behavior.
- `AS_OF_DATE` can pin "today" for reproducible demos and tests. The default uses
  the system date.

## Observability

- `observability.py` configures providers once during FastAPI startup. With
  `APPLICATIONINSIGHTS_CONNECTION_STRING`, it calls Azure Monitor's
  `configure_azure_monitor()` first, then Agent Framework's
  `enable_instrumentation()` instead of `configure_otel_providers()`, so a single
  provider exports GenAI spans to Application Insights. `ENABLE_SENSITIVE_DATA`
  controls prompt/completion/tool payload capture. Without the connection string,
  console exporters are enabled via `ENABLE_CONSOLE_EXPORTERS` and
  `OTEL_EXPORTER_OTLP_ENDPOINT` enables OTLP export. Setup failures are logged
  and never block the app.
- `TripState.handoff_log` is the independent source of truth for the timeline and
  evals, so observability does not require a collector.

## GUI and API

- FastAPI serves the API and static GUI from the same app.
- `POST /api/sessions/{id}/messages` returns an SSE stream. Events include
  `handoff`, `agent_note`, `message_delta`, `message_done` (Concierge only),
  `tool_call`, `tool_result`, `state_update`, `usage`, `awaiting_user`, `error`,
  and `done`.
- The trace drawer renders tool calls/results, specialist `agent_note` entries,
  and handoffs from `TripState.trace`. The developer panel was removed; the trace
  drawer remains the only place specialist notes are shown.
- The browser renders from `state_update` snapshots, not from parsing agent prose.
- Sessions are in-memory with TTL, max count, per-IP rate limiting, a lock against
  concurrent turns, and a 2,000-character message limit.

## Azure OpenAI model

- The default deployment is `gpt-6-luna`, a reasoning model. The Azure value is a
  deployment name, so the resource must have a Global Standard deployment created
  from that model (or `AZURE_OPENAI_DEPLOYMENT` must be changed to the actual name).
- The cost guard uses Global Standard rates: $0.10 input / $0.50 output per 1M
  tokens for short context, and $0.20 / $0.75 above 272k input tokens. Cached
  input is not modeled. Source: https://azure.microsoft.com/en-us/pricing/details/azure-openai
- The app uses `OpenAIChatClient` on the Responses API with `api-version=preview`
  and medium reasoning effort. This preserves reasoning while calling tools;
  Chat Completions would require `reasoning_effort=none` for GPT-6 Luna tools.

## Deployment

- The container image is built locally and pushed to GHCR; ACA pulls it with a
  GHCR PAT stored as a Container App secret. There is no CI/CD pipeline.
- `infra/main.bicep` deploys Log Analytics, an ACA environment, the container
  app, a system-assigned identity, health probes, and the Cognitive Services
  OpenAI User role assignment. Deployment is run from Azure Cloud Shell.
- The app uses `DefaultAzureCredential`: Azure CLI locally and managed identity
  in ACA. No Azure OpenAI key is stored in the deployment.
- Sessions are not persisted. ACA uses `minReplicas: 0` and `maxReplicas: 1`:
  idle compute is not billed, the first request after idle cold-starts, and the
  in-memory session is reset. `ensureSession()` recreates a session, but the
  previous conversation context is lost. No replicas above one means rate-limit
  and session state are never split across instances.
- Ingress is public by default. An optional IP allow-list is available through
  `allowedIpRanges`; there is no application login.
- Bicep creates a workspace-based Application Insights resource and passes its
  connection string to the container as a secret, so GenAI traces are queryable
  in the portal alongside ACA stdout/stderr. The first 5 GB of Analytics ingestion
  per billing account per month is free and 31-day retention is included, so demo
  telemetry is expected to be free. OTLP export remains optional through
  `OTEL_EXPORTER_OTLP_ENDPOINT`.
