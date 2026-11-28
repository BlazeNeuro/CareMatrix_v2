"""Tests for structured JSON logging and request-ID middleware."""

import io
import json
import logging

import httpx

from app.core.logging import configure_logging, get_logger
from main import create_app


def test_configure_logging_emits_valid_json() -> None:
    """Structlog emits parseable JSON records with event and structured fields."""
    configure_logging(log_level="INFO", json_logs=True)
    stream = io.StringIO()
    root_logger = logging.getLogger()
    original_stream = root_logger.handlers[0].stream
    root_logger.handlers[0].stream = stream
    try:
        logger = get_logger("tests.logging")
        logger.info("hospital_search_executed", radius_km=10.0, matched=4)
    finally:
        root_logger.handlers[0].stream = original_stream

    line = stream.getvalue().strip().splitlines()[-1]
    parsed = json.loads(line)
    assert parsed["event"] == "hospital_search_executed"
    assert parsed["level"] == "info"
    assert parsed["radius_km"] == 10.0
    assert parsed["matched"] == 4
    assert "timestamp" in parsed


async def test_request_id_header_is_propagated_and_generated(test_settings) -> None:
    """HTTP middleware preserves caller X-Request-ID or generates a UUID."""
    app = create_app(test_settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp_with_id = await client.get("/health", headers={"X-Request-ID": "req-test-123"})
        assert resp_with_id.headers["X-Request-ID"] == "req-test-123"

        resp_auto = await client.get("/health")
        assert len(resp_auto.headers["X-Request-ID"]) == 36
