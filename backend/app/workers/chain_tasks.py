"""Celery background tasks for resilient Hyperledger Besu audit anchoring."""

import asyncio
from datetime import UTC, datetime
from uuid import UUID

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.audit_event import AuditEvent
from app.services.chain import get_chain_sync_service
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


async def _sync_single_event_async(audit_event_id: UUID) -> dict[str, str | None]:
    settings = get_settings()
    sync_service = get_chain_sync_service(settings)
    factory = get_session_factory()
    async with factory() as db:
        event = await db.get(AuditEvent, audit_event_id)
        if event is None:
            return {"status": "not_found", "chain_tx_hash": None}
        await sync_service.process_event(db, event)
        await db.commit()
        return {
            "status": event.chain_sync_status,
            "chain_tx_hash": event.chain_tx_hash,
        }


async def _flush_pending_batch_async(limit: int = 50) -> dict[str, int]:
    settings = get_settings()
    sync_service = get_chain_sync_service(settings)
    factory = get_session_factory()
    async with factory() as db:
        return await sync_service.process_pending_batch(db, limit=limit)


@celery_app.task(name="app.workers.chain_tasks.sync_audit_event_to_chain_task")
def sync_audit_event_to_chain_task(audit_event_id: str) -> dict[str, str | None]:
    """Attempt to anchor one AuditEvent to Besu; schedule DB backoff retry if down."""
    try:
        return asyncio.run(_sync_single_event_async(UUID(audit_event_id)))
    except Exception as exc:  # pragma: no cover - defensive worker guard
        logger.warning(
            "chain_worker_exception",
            audit_event_id=audit_event_id,
            error=str(exc),
            timestamp=datetime.now(UTC).isoformat(),
        )
        return {"status": "error", "chain_tx_hash": None}


@celery_app.task(name="app.workers.chain_tasks.flush_pending_chain_events_task")
def flush_pending_chain_events_task(limit: int = 50) -> dict[str, int]:
    """Drain pending/due audit_events through the Besu retry queue."""
    return asyncio.run(_flush_pending_batch_async(limit=limit))
