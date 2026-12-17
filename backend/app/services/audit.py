"""Audit event helper recording non-PHI state transitions and queueing Besu sync."""

from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.audit_event import AuditEvent

logger = get_logger(__name__)


class AuditEventType(StrEnum):
    """Canonical Phase 2 request lifecycle audit event types."""

    RAISED = "raised"
    NOTIFIED = "notified"
    RADIUS_EXPANDED = "radius_expanded"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"
    CLOSED = "closed"


@event.listens_for(Session, "after_flush")
def _track_pending_audit_events(session: Session, _flush_context: Any) -> None:
    """Remember newly flushed AuditEvent IDs without tx hashes so after_commit can enqueue."""
    pending: list[UUID] = session.info.setdefault("_pending_chain_audit_ids", [])
    for obj in session.new:
        if (
            isinstance(obj, AuditEvent)
            and obj.chain_tx_hash is None
            and obj.chain_sync_status == "pending"
            and obj.id not in pending
        ):
            pending.append(obj.id)


@event.listens_for(Session, "after_commit")
def _enqueue_chain_sync_after_commit(session: Session) -> None:
    """Dispatch Celery chain-sync tasks post-commit without ever failing the main app flow."""
    pending: list[UUID] = session.info.pop("_pending_chain_audit_ids", [])
    if not pending:
        return
    settings = get_settings()
    if not settings.BESU_ENABLED:
        return
    try:
        from app.workers.chain_tasks import sync_audit_event_to_chain_task

        for audit_id in pending:
            sync_audit_event_to_chain_task.delay(str(audit_id))
    except Exception as exc:
        # Chain or broker outage must NEVER block the main HTTP/DB workflow.
        logger.warning("chain_sync_enqueue_skipped", error=str(exc))


@event.listens_for(Session, "after_rollback")
def _clear_pending_audit_events_on_rollback(session: Session) -> None:
    """Discard queued audit IDs if the surrounding transaction rolled back."""
    session.info.pop("_pending_chain_audit_ids", None)


async def record_audit_event(
    session: AsyncSession,
    *,
    entity_type: str,
    entity_id: UUID,
    event_type: AuditEventType | str,
    payload: dict[str, Any] | None = None,
    chain_tx_hash: str | None = None,
) -> AuditEvent:
    """Append an immutable AuditEvent row inside the active DB transaction."""
    resolved_type = (
        event_type.value if isinstance(event_type, AuditEventType) else event_type
    )
    event_row = AuditEvent(
        entity_type=entity_type,
        entity_id=entity_id,
        event_type=resolved_type,
        payload_json=payload or {},
        chain_tx_hash=chain_tx_hash,
        chain_sync_status="synced" if chain_tx_hash else "pending",
    )
    session.add(event_row)
    await session.flush()
    return event_row
