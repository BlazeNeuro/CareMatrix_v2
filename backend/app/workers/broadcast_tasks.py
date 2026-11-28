"""Celery tasks driving automatic radius expansion for unanswered requests."""

import asyncio
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.logging import get_logger
from app.services.broadcast import CeleryExpansionScheduler, process_radius_expansion_step
from app.services.notifications import get_notification_dispatcher
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


async def _execute_expansion(request_id: UUID, expected_radius_km: float) -> str:
    """Run one radius expansion step inside a self-contained NullPool async session."""
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    try:
        async with session_factory() as session:
            outcome = await process_radius_expansion_step(
                session,
                request_id=request_id,
                expected_radius_km=expected_radius_km,
                dispatcher=get_notification_dispatcher(redis_url=settings.REDIS_URL),
                scheduler=CeleryExpansionScheduler(),
            )
            return outcome.action
    finally:
        await engine.dispose()


@celery_app.task(
    name="medilink.expand_request_radius",
    bind=True,
    max_retries=3,
    default_retry_delay=5,
)
def expand_request_radius_task(
    self,
    request_id: str,
    expected_radius_km: float,
) -> str:
    """Celery task invoked after urgency timeout to expand broadcast radius."""
    try:
        return asyncio.run(_execute_expansion(UUID(request_id), expected_radius_km))
    except Exception as exc:
        logger.exception(
            "expand_request_radius_task_error",
            request_id=request_id,
            expected_radius_km=expected_radius_km,
        )
        raise self.retry(exc=exc) from exc
