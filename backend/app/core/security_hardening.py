"""Input sanitization (XSS/SQLi defense-in-depth) and HTTP security headers middleware."""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

XSS_PATTERN = re.compile(
    r"<\s*script\b|</\s*script>|javascript\s*:|on(?:error|load|click|mouseover)\s*=",
    re.IGNORECASE,
)

SQLI_PATTERN = re.compile(
    r"(?:'|\")\s*(?:or|and)\s+['\"]?\d+['\"]?\s*=\s*['\"]?\d+|"
    r"\bunion\s+(?:all\s+)?select\b|"
    r";\s*(?:drop|delete|truncate|alter)\s+(?:table|database)\b",
    re.IGNORECASE,
)

SENSITIVE_PATH_PREFIXES = (
    "/oauth",
    "/patient",
    "/fhir",
    "/reports",
    "/dpdp",
    "/abdm",
    "/api/v1/developer",
    "/api/v1/patient",
    "/api/v1/fhir",
    "/api/v1/reports",
    "/api/v1/dpdp",
    "/api/v1/abdm",
)


def contains_unsafe_payload(text: str) -> str | None:
    """Return violation label if string matches XSS or SQL injection signature."""
    if "\x00" in text:
        return "null_byte_injection"
    if XSS_PATTERN.search(text):
        return "xss_signature"
    if SQLI_PATTERN.search(text):
        return "sqli_signature"
    return None


def scan_json_value(value: Any) -> str | None:
    """Recursively scan JSON structures for XSS / SQLi strings."""
    if isinstance(value, str):
        return contains_unsafe_payload(value)
    if isinstance(value, list):
        for item in value:
            found = scan_json_value(item)
            if found:
                return found
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                found = contains_unsafe_payload(k)
                if found:
                    return found
            found = scan_json_value(v)
            if found:
                return found
    return None


class SecurityHardeningMiddleware(BaseHTTPMiddleware):
    """Enforce defense-in-depth XSS/SQLi payload scanning and strict security headers."""

    async def dispatch(self, request: Request, call_next):
        for key, val in request.query_params.multi_items():
            violation = contains_unsafe_payload(key) or contains_unsafe_payload(val)
            if violation:
                return JSONResponse(
                    status_code=400,
                    content={"detail": f"Unsafe query input rejected ({violation})."},
                )

        content_type = request.headers.get("content-type", "").lower()
        if request.method in ("POST", "PUT", "PATCH") and "application/json" in content_type:
            body_bytes = await request.body()
            if body_bytes:
                try:
                    parsed = json.loads(body_bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    parsed = None
                if parsed is not None:
                    violation = scan_json_value(parsed)
                    if violation:
                        return JSONResponse(
                            status_code=400,
                            content={"detail": f"Unsafe JSON payload rejected ({violation})."},
                        )

        response = await call_next(request)
        path = request.url.path
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains; preload"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        if not path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        if path.startswith(SENSITIVE_PATH_PREFIXES):
            response.headers["Cache-Control"] = "no-store"
        return response
