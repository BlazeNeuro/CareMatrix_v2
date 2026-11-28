"""Health-check response schemas."""

from typing import Literal

from pydantic import BaseModel


class DependencyCheck(BaseModel):
    """Connectivity status for an infrastructure dependency."""

    status: Literal["up", "down"]
    detail: str | None = None


class HealthResponse(BaseModel):
    """Service health response verifying PostGIS and Redis reachability."""

    status: Literal["ok", "degraded"]
    service: str
    environment: str
    data_residency_region: str
    postgis: DependencyCheck
    redis: DependencyCheck
