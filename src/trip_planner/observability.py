"""OpenTelemetry setup for Agent Framework.

When ``APPLICATIONINSIGHTS_CONNECTION_STRING`` is set, Agent Framework telemetry
is exported to Azure Monitor/Application Insights. Otherwise console exporters
are enabled locally, or an OTLP collector can be used through
``OTEL_EXPORTER_OTLP_ENDPOINT``. Setup is idempotent and telemetry failures never
block the app from serving requests.
"""

from __future__ import annotations

import logging
import os

from trip_planner.config import settings

_configured = False


def configure_observability() -> None:
    global _configured
    if _configured:
        return
    _configured = True
    os.environ.setdefault("OTEL_SERVICE_NAME", "trip-planner")

    if settings.applicationinsights_connection_string:
        os.environ.setdefault(
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "SPAN_AND_EVENT"
        )
        os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "gen_ai_latest_experimental")
        os.environ.setdefault("AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING", "true")
        try:
            from agent_framework.observability import enable_instrumentation
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(
                connection_string=settings.applicationinsights_connection_string
            )
            enable_instrumentation(enable_sensitive_data=settings.telemetry_sensitive_data)
            return
        except Exception as exc:  # noqa: BLE001 - telemetry must never break the app
            logging.getLogger(__name__).warning("Azure Monitor setup skipped: %s", exc)
            return

    if settings.otel_console_exporters and not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        os.environ.setdefault("ENABLE_CONSOLE_EXPORTERS", "true")
    try:
        from agent_framework.observability import configure_otel_providers

        configure_otel_providers(enable_sensitive_data=settings.telemetry_sensitive_data)
    except Exception as exc:  # noqa: BLE001 - telemetry must never break the app
        logging.getLogger(__name__).warning("OpenTelemetry setup skipped: %s", exc)
