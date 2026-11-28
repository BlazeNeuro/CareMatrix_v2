"""FastAPI application entrypoint with security hardening, metrics, and structured logs."""

from time import perf_counter
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_v1_router, root_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    render_prometheus_metrics,
)
from app.core.security_hardening import SecurityHardeningMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the MediLink FastAPI application."""
    resolved = settings or get_settings()
    configure_logging(log_level=resolved.LOG_LEVEL, json_logs=resolved.LOG_JSON)
    logger = get_logger("medilink.http")

    application = FastAPI(
        title=resolved.APP_NAME,
        version="0.1.0",
        debug=resolved.DEBUG,
        docs_url="/docs" if resolved.APP_ENV != "production" else None,
        redoc_url="/redoc" if resolved.APP_ENV != "production" else None,
    )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved

    dev_origin_regex = (
        r"^https?://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$"
        if resolved.APP_ENV in ("development", "test")
        else None
    )

    application.add_middleware(SecurityHardeningMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.CORS_ORIGINS,
        allow_origin_regex=resolved.CORS_ORIGIN_REGEX or dev_origin_regex,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @application.middleware("http")
    async def structured_request_logging_and_metrics(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_s = perf_counter() - started
            duration_ms = round(duration_s * 1000, 2)
            route = request.scope.get("route")
            path_label = route.path if route else request.url.path
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                path=path_label,
                status="500",
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                path=path_label,
            ).observe(duration_s)
            logger.exception("request_failed", duration_ms=duration_ms)
            raise
        finally:
            structlog.contextvars.clear_contextvars()

        duration_s = perf_counter() - started
        duration_ms = round(duration_s * 1000, 2)
        route = request.scope.get("route")
        path_label = route.path if route else request.url.path
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            path=path_label,
            status=str(response.status_code),
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            path=path_label,
        ).observe(duration_s)

        response.headers["X-Request-ID"] = request_id
        logger.info(
            "request_completed",
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response

    @application.get("/metrics", include_in_schema=False)
    async def prometheus_metrics():
        return render_prometheus_metrics()

    application.include_router(root_router)
    application.include_router(api_v1_router, prefix=resolved.API_V1_PREFIX)
    return application


app = create_app()
