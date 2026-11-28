"""Prometheus metrics registry for MediLink HTTP, broadcasts, consent, and Besu chain."""

from fastapi import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

HTTP_REQUESTS_TOTAL = Counter(
    "medilink_http_requests_total",
    "Total HTTP requests handled by MediLink API",
    ["method", "path", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "medilink_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

BROADCAST_RAISED_TOTAL = Counter(
    "medilink_broadcast_raised_total",
    "Emergency resource requests raised",
    ["urgency"],
)

BROADCAST_FAILED_TOTAL = Counter(
    "medilink_broadcast_failed_total",
    "Failed broadcast notification deliveries or job errors",
)

BROADCAST_RADIUS_EXPANSIONS_TOTAL = Counter(
    "medilink_broadcast_radius_expansions_total",
    "Automatic radius expansion steps executed",
)

BROADCAST_LATENCY_SECONDS = Histogram(
    "medilink_broadcast_latency_seconds",
    "End-to-end PostGIS + dispatch broadcast latency in seconds",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

CHAIN_QUEUE_BACKLOG = Gauge(
    "medilink_chain_queue_backlog",
    "Number of pending audit_events awaiting Hyperledger Besu confirmation",
)

CHAIN_SYNC_FAILURES_TOTAL = Counter(
    "medilink_chain_sync_failures_total",
    "Total Besu audit synchronization failures triggering retries",
)

CONSENT_DENIED_TOTAL = Counter(
    "medilink_consent_denied_total",
    "Denied patient data access attempts due to missing/expired/revoked consent",
    ["reason"],
)

TAMPER_DETECTED_TOTAL = Counter(
    "medilink_tamper_detected_total",
    "Encrypted report integrity mismatches or GCM tag failures",
)


def render_prometheus_metrics() -> Response:
    """Expose Prometheus text exposition metrics."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
