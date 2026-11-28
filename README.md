# Trip Planner

A simulated, multi-agent trip planner built with the **Microsoft Agent Framework**
Python handoff orchestration. Five agents collaborate through a deterministic tool
layer over a committed synthetic dataset. A FastAPI/SSE backend streams every
handoff, tool call, state change, and token/cost update to a responsive browser GUI.

No real bookings, payments, RAG, or external travel APIs are used. Flights, hotels,
activities, events, climate, and prices are generated demo data.

![Trip Planner GUI](docs/screenshot.png)

## Handoff graph

```
Concierge ──> Scout ──> Logistics ──> Budget ──> Itinerary
    ^            │           │            │           │
    └────────────┴───────────┴────────────┴───────────┘
```

- **Concierge** is the only user-facing agent and the only source of chat
  messages. It gathers requirements, negotiates conflicts, and presents the final
  plan. Specialists emit at most a one-line internal note, shown in the trace
  drawer and working line, never in the chat.
- **Scout** shortlists destinations, checks climate fit, and reroutes when a
  destination cannot satisfy the requested interests.
- **Logistics** selects flights and hotels, and returns to Concierge when dates are
  unavailable or hotels are sold out.
- **Budget** computes every total with pure Python (the LLM never does arithmetic),
  asks Logistics for cheaper options, and escalates persistent overruns.
- **Itinerary** builds and validates day plans with opening hours, travel time,
  daily caps, closed days, and weather-aware indoor preferences.

All tools read and write one Pydantic `TripState` per session. The GUI receives
`state_update` events, so it never reconstructs business state from prose.

## Quick start (offline demo, no Azure)

```bash
uv sync
uv run python scripts/generate_mock_data.py
TRIP_PLANNER_OFFLINE=1 MOCK_LATENCY_MS=0 \
  uv run uvicorn trip_planner.api:app --reload --port 8000
```

Open <http://localhost:8000>. Offline mode uses a deterministic conductor that
drives the same tools and handoff graph without an LLM. It is clearly labelled as
a simulation in the UI.

Try these prompts:

- `5 days in March from Cairo for two, about $3,000, warm weather, food and history, relaxed pace`
- `4 days in Tokyo from London for two, $1,200 total` then `Okay, raise it to $5,000`
- `5 days in January in Reykjavik from London for two, $4,000, warm weather, nature`
- `3 nights in Rome from London for two on March 15, $4,000, history and art`
- `3 nights in Hallstatt from Berlin for two, $3,000, nightlife`
- `I want to plan a trip`

## Azure OpenAI mode

```bash
cp .env.example .env
# set AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_DEPLOYMENT
az login   # DefaultAzureCredential uses Azure CLI locally; ACA uses managed identity
uv run uvicorn trip_planner.api:app --reload --port 8000
```

Set `TRIP_PLANNER_OFFLINE=0` in `.env`. The real path builds five
`OpenAIChatClient` agents on the Azure OpenAI Responses API with medium reasoning
effort and a `HandoffBuilder` workflow. It was not executed in this environment
because no Azure credentials were available; see `docs/DECISIONS.md`.

For LangSmith-like traces, set `APPLICATIONINSIGHTS_CONNECTION_STRING` in `.env`
from an Application Insights resource and set `ENABLE_SENSITIVE_DATA=true` to
include prompts, completions, and tool payloads. Traces appear under
**Transaction search** in the Application Insights portal.

Set an Azure Cost Management budget alert at **$50** before running LLM evals or
demos. The app also enforces a per-session cost ceiling.

## Deploy to Azure Container Apps

Deployment is manual: push the image to GHCR, then run the Bicep deployment from
Azure Cloud Shell. There is no CI/CD pipeline.

Prerequisites:

- Docker locally for the image build.
- A GHCR PAT with `write:packages` to push, and a separate PAT with
  `read:packages` for the Container App pull secret.
- An existing Azure OpenAI resource with a Global Standard `gpt-6-luna` deployment.
- Permission to create role assignments in the Azure OpenAI resource group.

The app sends `AZURE_OPENAI_DEPLOYMENT` as the model value and uses
`AZURE_OPENAI_API_VERSION=preview` for the Responses API. If your deployment has
a different name, set that variable instead.

Build and push the image:

```bash
export GHCR_USERNAME=your-github-user
export GHCR_PAT=ghp_token_with_write_packages
export IMAGE=ghcr.io/$GHCR_USERNAME/trip-planner:0.1.0
./scripts/push_ghcr.sh
```

In Azure Cloud Shell, clone the repo and deploy:

```bash
export RESOURCE_GROUP=rg-trip-planner
export LOCATION=eastus2
export NAME_PREFIX=trip-planner
export IMAGE=ghcr.io/your-github-user/trip-planner:0.1.0
export GHCR_USERNAME=your-github-user
export AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com
export AZURE_OPENAI_ACCOUNT_NAME=your-openai-account
export AZURE_OPENAI_RESOURCE_GROUP=your-openai-resource-group
export AZURE_OPENAI_DEPLOYMENT=gpt-6-luna
export AZURE_OPENAI_API_VERSION=preview
read -rsp "GHCR pull PAT: " GHCR_PAT
export GHCR_PAT
./scripts/deploy_aca.sh
```

The Bicep deployment creates a Log Analytics workspace, a workspace-based
Application Insights resource, an ACA environment, the container app, a
system-assigned identity, and the **Cognitive Services OpenAI User** role
assignment. It configures GHCR pull credentials, health probes, and
a single replica that scales to zero when idle, so there is no ACA compute charge
while idle. The first request after idle cold-starts and resets the in-memory session.

To restrict ingress to known IP ranges:

```bash
export ALLOWED_IP_RANGES='["203.0.113.10/32"]'
```

Prompt/completion/tool payload capture is on by default. To disable it, set
`CAPTURE_SENSITIVE_TELEMETRY=false` before deploying.

No application authentication is configured. Without an IP allow-list, the demo
is publicly reachable. In-memory sessions are lost on restart or scale-in, which
is why `maxReplicas` is fixed at `1`.

Follow logs or restart the active revision:

```bash
az containerapp logs show --resource-group "$RESOURCE_GROUP" --name "$NAME_PREFIX-app" --follow
az containerapp revision restart --resource-group "$RESOURCE_GROUP" --name "$NAME_PREFIX-app" --revision "$(az containerapp revision list --resource-group "$RESOURCE_GROUP" --name "$NAME_PREFIX-app" --query '[0].name' -o tsv)"
```

## Tests and evals

```bash
uv run pytest
uv run ruff check .
uv run python evals/run_evals.py --offline
uv run python -m evals.run_evals --offline --repeat 2
```

The eval harness runs 12 YAML scenarios and checks routing, required handoffs,
final state, budget arithmetic, dataset grounding, itinerary validity, and safety
limits. It writes `evals/results/latest.md` with routing accuracy, budget
correctness, groundedness, itinerary validity, average handoffs/tokens/USD, and
total eval cost. `--azure` switches to the real handoff workflow and requires
Azure configuration; `--repeat N` measures consistency.

Current offline result: **12/12 scenarios pass**, **35 tests pass**, ruff clean.

## Data

The committed dataset lives in `data/`:

| File | Contents |
| --- | --- |
| `destinations.json` | 25 destinations, 10 origins, cost tiers |
| `flights.json` | 243 origin/destination routes |
| `hotels.json` | 238 hotels |
| `activities.json` | 568 activities |
| `events.json` | 47 recurring annual events |
| `climate.json` | 12 monthly climate rows per destination |

Regenerate deterministically with:

```bash
uv run python scripts/generate_mock_data.py
```

Pricing and availability are pure functions of item ids, dates, and a fixed seed.
The same query always returns the same result.

## Observability

When `APPLICATIONINSIGHTS_CONNECTION_STRING` is set, the app configures Azure
Monitor OpenTelemetry first and then enables Agent Framework instrumentation.
Traces appear in Application Insights under Transaction search and end-to-end
transaction details. `ENABLE_SENSITIVE_DATA=true` adds prompts, completions, and
tool payloads; it is off by default locally and on by default in the ACA
deployment (`CAPTURE_SENSITIVE_TELEMETRY=true`).

Without a connection string, console exporters are on by default; set
`OTEL_EXPORTER_OTLP_ENDPOINT` (for example `http://localhost:4318`) and
`OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf` to export to an OTLP collector. Set
`ENABLE_CONSOLE_EXPORTERS=false` to silence console output. Handoffs are also
recorded independently in `TripState.handoff_log`, so the GUI timeline and evals
never depend on an external collector.

## Safety and cost controls

- Per-session turn limit (`MAX_TOTAL_TURNS`, default 25).
- Handoff pair loop guard (`MAX_HANDOFFS_BETWEEN_PAIR`, default 3).
- Tool call cap per agent turn (`MAX_TOOL_CALLS_PER_TURN`, default 12).
- Estimated token-cost ceiling (`MAX_USD_PER_SESSION`, default $0.30).
- Cost estimates use GPT-6 Luna Global Standard rates: $0.10 input / $0.50 output
  per 1M tokens, switching to $0.20 / $0.75 above 272k input tokens. Cached input
  is not modeled. See [Azure OpenAI pricing](https://azure.microsoft.com/en-us/pricing/details/azure-openai).
- Input length limit, per-IP rate limit, session TTL, and max session count.
- Secrets are read only from the environment/`.env`; nothing is committed.

## Layout

```
src/trip_planner/
  api.py           FastAPI routes, SSE, static GUI
  agents.py        agent instructions and Azure client construction
  workflow.py      HandoffBuilder graph and framework-event translation
  offline.py       deterministic offline conductor
  state.py         TripState and all domain models
  tools/           Concierge, Scout, Logistics, Budget, Itinerary tools
  providers/       mock providers over data/
  scheduler.py     deterministic itinerary builder/validator
  budget.py        pure budget math
  pricing.py       deterministic availability and pricing
  web/             HTML, CSS, JS GUI
scripts/           data generator, GHCR push, ACA deployment
infra/             Bicep templates for ACA, Log Analytics, and role assignment
evals/             YAML scenarios and harness
tests/             pytest suite
docs/DECISIONS.md  assumptions, deviations, and implementation notes
Dockerfile         container image for ACA
```

## Limitations

- Demo data only; not suitable for real travel decisions.
- No booking, payment, visa, or live availability integration.
- The offline conductor is a development/demo fallback, not the LLM handoff path.
- The Azure OpenAI path is implemented but unverified without credentials.
