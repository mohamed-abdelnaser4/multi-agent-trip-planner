"""Application configuration.

All secrets are read from the environment (or a local ``.env`` file). Nothing in
this module talks to Azure; the chat client is built lazily by ``workflow.py``.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
WEB_DIR = PACKAGE_ROOT / "web"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    azure_openai_endpoint: str | None = Field(default=None, alias="AZURE_OPENAI_ENDPOINT")
    azure_openai_api_version: str = Field(default="preview", alias="AZURE_OPENAI_API_VERSION")
    azure_openai_deployment: str = Field(default="gpt-6-luna", alias="AZURE_OPENAI_DEPLOYMENT")
    azure_openai_api_key: str | None = Field(default=None, alias="AZURE_OPENAI_API_KEY")

    # When set, the app uses a deterministic scripted chat client instead of
    # Azure OpenAI. Useful for offline demos and tests. Recorded in DECISIONS.md.
    offline_mode: bool = Field(default=False, alias="TRIP_PLANNER_OFFLINE")

    mock_latency_ms: int = Field(default=150, alias="MOCK_LATENCY_MS")
    mock_failure_rate: float = Field(default=0.0, alias="MOCK_FAILURE_RATE")
    as_of_date: date | None = Field(default=None, alias="AS_OF_DATE")

    max_total_turns: int = Field(default=25, alias="MAX_TOTAL_TURNS")
    max_handoffs_between_pair: int = Field(default=3, alias="MAX_HANDOFFS_BETWEEN_PAIR")
    max_usd_per_session: float = Field(default=0.30, alias="MAX_USD_PER_SESSION")
    max_tool_calls_per_turn: int = Field(default=12, alias="MAX_TOOL_CALLS_PER_TURN")
    max_message_chars: int = Field(default=2000, alias="MAX_MESSAGE_CHARS")

    session_ttl_seconds: int = Field(default=3600, alias="SESSION_TTL_SECONDS")
    max_sessions: int = Field(default=50, alias="MAX_SESSIONS")
    rate_limit_per_minute: int = Field(default=60, alias="RATE_LIMIT_PER_MINUTE")

    temperature: float = Field(default=0.2, alias="TEMPERATURE")
    applicationinsights_connection_string: str | None = Field(
        default=None, alias="APPLICATIONINSIGHTS_CONNECTION_STRING"
    )
    otlp_endpoint: str | None = Field(default=None, alias="OTEL_EXPORTER_OTLP_ENDPOINT")
    otel_console_exporters: bool = Field(default=True, alias="ENABLE_CONSOLE_EXPORTERS")
    telemetry_sensitive_data: bool = Field(default=False, alias="ENABLE_SENSITIVE_DATA")

    @property
    def today(self) -> date:
        return self.as_of_date or date.today()


settings = Settings()
