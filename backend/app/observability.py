from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import json
import logging
from typing import Any

from fastapi import FastAPI
from opentelemetry import metrics, trace

from app.core.config import Settings
from app.core.request_context import request_id_context


@dataclass
class ObservabilityRuntime:
    tracer_provider: Any
    meter_provider: Any
    request_counter: Any
    request_duration: Any

    def record_request(self, *, method: str, route: str, status_code: int, duration: float) -> None:
        attributes = {
            "http.request.method": method,
            "http.route": route,
            "http.response.status_code": status_code,
        }
        self.request_counter.add(1, attributes)
        self.request_duration.record(duration, attributes)

    def shutdown(self) -> None:
        if self.meter_provider is not None:
            self.meter_provider.shutdown()
        if self.tracer_provider is not None:
            self.tracer_provider.shutdown()


def configure_observability(
    app: FastAPI,
    settings: Settings,
) -> ObservabilityRuntime:
    if not settings.otel_enabled:
        return ObservabilityRuntime(
            tracer_provider=None,
            meter_provider=None,
            request_counter=metrics.get_meter("documind.api").create_counter(
                "documind.http.requests"
            ),
            request_duration=metrics.get_meter("documind.api").create_histogram(
                "documind.http.request.duration",
                unit="s",
            ),
        )

    from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
        OTLPMetricExporter,
    )
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
        OTLPSpanExporter,
    )
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    endpoint_secret = settings.otel_exporter_otlp_endpoint
    if endpoint_secret is None:
        raise ValueError("OTEL_EXPORTER_OTLP_ENDPOINT must be set")
    endpoint = endpoint_secret.get_secret_value().rstrip("/")
    resource = Resource.create({"service.name": settings.otel_service_name})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
    )
    trace.set_tracer_provider(tracer_provider)

    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics")
    )
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[metric_reader],
    )
    metrics.set_meter_provider(meter_provider)
    meter = metrics.get_meter("documind.api")
    return ObservabilityRuntime(
        tracer_provider=tracer_provider,
        meter_provider=meter_provider,
        request_counter=meter.create_counter("documind.http.requests"),
        request_duration=meter.create_histogram(
            "documind.http.request.duration",
            unit="s",
        ),
    )


def tracer_for(name: str):
    return trace.get_tracer(name)


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = request_id_context.get()
        return True


class _StructuredLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        for field in (
            "http_method",
            "http_path",
            "http_status_code",
            "duration_ms",
            "job_id",
            "stage",
        ):
            if hasattr(record, field):
                entry[field] = getattr(record, field)
        if record.exc_info and record.exc_info[0] is not None:
            entry["exception_type"] = record.exc_info[0].__name__
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_request_logging() -> None:
    root = logging.getLogger()
    if root.level > logging.INFO:
        root.setLevel(logging.INFO)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    formatter = _StructuredLogFormatter()
    for handler in root.handlers:
        if not any(isinstance(item, _RequestIdFilter) for item in handler.filters):
            handler.addFilter(_RequestIdFilter())
        handler.setFormatter(formatter)
