"""OpenTelemetry set-up: Application Insights in Azure, OTLP collector locally, no-op otherwise."""
from __future__ import annotations

import logging
import os

from opentelemetry import metrics, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

log = logging.getLogger(__name__)
_configured = False


def setup_telemetry(service_name: str, app=None, engine=None) -> None:
    """Configure traces, metrics and logs export. The service name becomes the cloud role name."""
    global _configured
    os.environ.setdefault("OTEL_SERVICE_NAME", service_name)
    if not _configured:
        conn = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING")
        otlp = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
        resource = Resource.create({"service.name": service_name, "service.namespace": "smart-hospital"})
        if conn:
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(connection_string=conn, resource=resource,
                                    logger_name="", enable_live_metrics=True)
            log.info("telemetry.configured", extra={"exporter": "azure-monitor"})
        elif otlp:
            from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            tp = TracerProvider(resource=resource)
            tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp, insecure=True)))
            trace.set_tracer_provider(tp)
            reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=otlp, insecure=True),
                                                   export_interval_millis=15000)
            metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
            log.info("telemetry.configured", extra={"exporter": "otlp"})
        else:
            # Traces still get ids (for log correlation) even without an exporter.
            trace.set_tracer_provider(TracerProvider(resource=resource))
        _configured = True

    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready")
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
    except Exception:  # pragma: no cover - instrumentation is best effort
        pass
    if engine is not None:
        try:
            from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

            SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
        except Exception:  # pragma: no cover
            pass


def tracer() -> trace.Tracer:
    return trace.get_tracer("smarthospital")
