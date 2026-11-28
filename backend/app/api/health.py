"""Health-check endpoint verifying PostgreSQL + PostGIS and Redis."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.logging import get_logger
from app.schemas.health import DependencyCheck, HealthResponse

router = APIRouter()
logger = get_logger(__name__)


@router.get("/health", response_model=HealthResponse, tags=["health"])
async def health_check(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> HealthResponse:
    """Verify PostGIS and Redis availability and report India data residency."""
    try:
        version_row = (await db.execute(text("SELECT PostGIS_Version()"))).scalar_one()
        postgis_check = DependencyCheck(status="up", detail=f"PostGIS {version_row}")
    except SQLAlchemyError as exc:
        logger.warning("health_postgis_down", error=str(exc))
        postgis_check = DependencyCheck(status="down", detail=exc.__class__.__name__)

    try:
        redis_client = Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
        try:
            await redis_client.ping()
            redis_check = DependencyCheck(status="up", detail="PONG")
        finally:
            await redis_client.aclose()
    except RedisError as exc:
        logger.warning("health_redis_down", error=str(exc))
        redis_check = DependencyCheck(status="down", detail=exc.__class__.__name__)

    is_healthy = postgis_check.status == "up" and redis_check.status == "up"
    if not is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if is_healthy else "degraded",
        service=settings.APP_NAME,
        environment=settings.APP_ENV,
        data_residency_region=settings.DATA_RESIDENCY_REGION,
        postgis=postgis_check,
        redis=redis_check,
    )
