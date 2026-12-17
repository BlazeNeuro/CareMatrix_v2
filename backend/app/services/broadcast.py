"""Request broadcast engine, ring expansion, response handling, and audit logging."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Protocol
from uuid import UUID

from geoalchemy2 import Geometry
from geoalchemy2.functions import ST_X, ST_Y
from sqlalchemy import cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.metrics import (
    BROADCAST_FAILED_TOTAL,
    BROADCAST_LATENCY_SECONDS,
    BROADCAST_RADIUS_EXPANSIONS_TOTAL,
    BROADCAST_RAISED_TOTAL,
)
from app.models.hospital import Hospital
from app.models.request import Request, RequestStatus
from app.models.request_notification import RequestNotification
from app.models.request_response import RequestResponse, ResponseStatus
from app.schemas.request import (
    CloseRequestPayload,
    CreateRequestPayload,
    RespondRequestPayload,
)
from app.services.audit import AuditEventType, record_audit_event
from app.services.hospital_geo import NearbyHospitalResult, find_hospitals_within_km
from app.services.notifications import (
    FeedEventPayload,
    NotificationDispatcher,
    NotificationPayload,
)
from app.services.radius import (
    get_next_radius_km,
    get_starting_radius_km,
    get_timeout_seconds,
)

logger = get_logger(__name__)

# Default request TTL covers full 5 -> 10 -> 25 -> 50 -> 100 km worst-case low-urgency escalation.
DEFAULT_EXPIRES_MINUTES = 180


class DomainError(Exception):
    """Base error mapped cleanly to HTTP status codes in API handlers."""

    status_code: int = 400

    def __init__(self, detail: str, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class NotFoundError(DomainError):
    """Requested entity does not exist."""

    status_code = 404


class ForbiddenError(DomainError):
    """Caller is not authorized or hospital is unverified."""

    status_code = 403


class ConflictError(DomainError):
    """State transition violates request lifecycle rules."""

    status_code = 409


class ExpansionScheduler(Protocol):
    """Scheduler abstraction for delayed radius-expansion background jobs."""

    def schedule_expansion(
        self,
        *,
        request_id: UUID,
        expected_radius_km: float,
        countdown_seconds: int,
    ) -> None:
        """Enqueue a delayed radius-expansion check for `request_id`."""


class CeleryExpansionScheduler:
    """Schedules Celery countdown tasks for automatic radius expansion."""

    def schedule_expansion(
        self,
        *,
        request_id: UUID,
        expected_radius_km: float,
        countdown_seconds: int,
    ) -> None:
        """Dispatch `expand_request_radius_task` with countdown delay."""
        from app.workers.broadcast_tasks import expand_request_radius_task

        expand_request_radius_task.apply_async(
            args=[str(request_id), expected_radius_km],
            countdown=countdown_seconds,
        )


@dataclass(frozen=True)
class RaiseRequestResult:
    """Result returned after persisting and broadcasting a new request."""

    request: Request
    notified_hospitals: list[NearbyHospitalResult]


@dataclass(frozen=True)
class ExpansionOutcome:
    """Outcome of executing one radius-expansion step."""

    action: str
    new_radius_km: float | None = None
    newly_notified_hospital_ids: list[UUID] = field(default_factory=list)


async def _get_hospital_with_coords(
    session: AsyncSession,
    hospital_id: UUID,
) -> tuple[Hospital, float, float]:
    """Fetch a hospital and its WGS84 (latitude, longitude) coordinates."""
    geom_expr = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    stmt = select(
        Hospital,
        ST_Y(geom_expr).label("latitude"),
        ST_X(geom_expr).label("longitude"),
    ).where(Hospital.id == hospital_id)
    row = (await session.execute(stmt)).one_or_none()
    if row is None:
        raise NotFoundError(f"Hospital '{hospital_id}' not found.")
    return row.Hospital, float(row.latitude), float(row.longitude)


async def _filter_and_record_new_notifications(
    session: AsyncSession,
    *,
    request_id: UUID,
    radius_km: float,
    candidates: list[NearbyHospitalResult],
) -> list[NearbyHospitalResult]:
    """Persist notifications only for hospitals not yet notified for `request_id`."""
    if not candidates:
        return []

    already_notified = set(
        (
            await session.scalars(
                select(RequestNotification.hospital_id).where(
                    RequestNotification.request_id == request_id
                )
            )
        ).all()
    )

    newly_notified: list[NearbyHospitalResult] = []
    for item in candidates:
        if item.hospital.id in already_notified:
            continue
        session.add(
            RequestNotification(
                request_id=request_id,
                hospital_id=item.hospital.id,
                radius_km=radius_km,
            )
        )
        newly_notified.append(item)
        already_notified.add(item.hospital.id)

    if newly_notified:
        await session.flush()

    return newly_notified


def _build_feed_event(
    event_type: str,
    request: Request,
    *,
    hospital_name: str | None = None,
    extra: dict[str, object] | None = None,
) -> FeedEventPayload:
    """Build a non-PHI live-feed sync event from a Request ORM row."""
    return FeedEventPayload(
        event_type=event_type,
        request_id=request.id,
        hospital_id=request.hospital_id,
        hospital_name=hospital_name,
        resource_type=request.resource_type.value,
        resource_name=request.resource_name,
        quantity=request.quantity,
        urgency=request.urgency.value,
        status=request.status.value,
        current_radius_km=request.current_radius_km,
        created_at=request.created_at,
        expires_at=request.expires_at,
        extra=extra or {},
    )


async def _dispatch_ring_alerts(
    dispatcher: NotificationDispatcher,
    *,
    request: Request,
    targets: list[NearbyHospitalResult],
    event_type: str,
    requester_hospital: Hospital | None = None,
) -> None:
    """Dispatch non-PHI alerts to each newly discovered hospital in a ring."""
    for target in targets:
        extra: dict[str, object] = {
            "distance_km": target.distance_km,
            "requester_hospital_id": str(request.hospital_id),
            "expires_at": request.expires_at.isoformat(),
        }
        if requester_hospital is not None:
            extra["requester_hospital_name"] = requester_hospital.name
        payload = NotificationPayload(
            event_type=event_type,
            request_id=request.id,
            hospital_id=target.hospital.id,
            resource_type=request.resource_type.value,
            resource_name=request.resource_name,
            quantity=request.quantity,
            urgency=request.urgency.value,
            current_radius_km=request.current_radius_km,
            message=(
                f"Urgent {request.urgency.value.upper()} request for "
                f"{request.quantity}x {request.resource_name} "
                f"({target.distance_km} km away)."
            ),
            extra=extra,
        )
        try:
            await dispatcher.dispatch_hospital_alert(
                hospital_id=target.hospital.id,
                phone_contact=target.hospital.contact,
                payload=payload,
            )
        except Exception:
            BROADCAST_FAILED_TOTAL.inc()
            raise


async def raise_request(
    session: AsyncSession,
    *,
    payload: CreateRequestPayload,
    dispatcher: NotificationDispatcher,
    scheduler: ExpansionScheduler,
) -> RaiseRequestResult:
    """Create a request, broadcast to initial radius, write audit logs, and schedule expansion."""
    broadcast_started = perf_counter()
    requester, req_lat, req_lon = await _get_hospital_with_coords(
        session, payload.hospital_id
    )
    if not requester.verified:
        raise ForbiddenError("Only verified hospitals can raise resource requests.")

    starting_radius = get_starting_radius_km(payload.urgency)
    ttl_minutes = payload.expires_in_minutes or DEFAULT_EXPIRES_MINUTES
    now = datetime.now(UTC)

    req = Request(
        hospital_id=requester.id,
        resource_type=payload.resource_type,
        resource_name=payload.resource_name,
        quantity=payload.quantity,
        urgency=payload.urgency,
        status=RequestStatus.OPEN,
        current_radius_km=starting_radius,
        created_at=now,
        expires_at=now + timedelta(minutes=ttl_minutes),
    )
    session.add(req)
    await session.flush()

    await record_audit_event(
        session,
        entity_type="request",
        entity_id=req.id,
        event_type=AuditEventType.RAISED,
        payload={
            "hospital_id": str(requester.id),
            "resource_type": req.resource_type.value,
            "resource_name": req.resource_name,
            "quantity": req.quantity,
            "urgency": req.urgency.value,
            "starting_radius_km": starting_radius,
        },
    )

    candidates = await find_hospitals_within_km(
        session,
        latitude=req_lat,
        longitude=req_lon,
        radius_km=starting_radius,
        verified_only=True,
        exclude_hospital_id=requester.id,
    )
    newly_notified = await _filter_and_record_new_notifications(
        session,
        request_id=req.id,
        radius_km=starting_radius,
        candidates=candidates,
    )

    await record_audit_event(
        session,
        entity_type="request",
        entity_id=req.id,
        event_type=AuditEventType.NOTIFIED,
        payload={
            "radius_km": starting_radius,
            "notified_count": len(newly_notified),
            "hospital_ids": [str(item.hospital.id) for item in newly_notified],
        },
    )

    await session.commit()
    await session.refresh(req)

    await _dispatch_ring_alerts(
        dispatcher,
        request=req,
        targets=newly_notified,
        event_type="request_alert",
        requester_hospital=requester,
    )
    await dispatcher.broadcast_feed_event(
        _build_feed_event(
            "feed_request_created",
            req,
            hospital_name=requester.name,
            extra={
                "hospital_latitude": req_lat,
                "hospital_longitude": req_lon,
            },
        ),
        exclude_hospital_ids={requester.id, *(t.hospital.id for t in newly_notified)},
    )

    scheduler.schedule_expansion(
        request_id=req.id,
        expected_radius_km=starting_radius,
        countdown_seconds=get_timeout_seconds(req.urgency),
    )

    BROADCAST_RAISED_TOTAL.labels(urgency=req.urgency.value).inc()
    BROADCAST_LATENCY_SECONDS.observe(perf_counter() - broadcast_started)

    logger.info(
        "request_raised_and_broadcast",
        request_id=str(req.id),
        hospital_id=str(requester.id),
        urgency=req.urgency.value,
        starting_radius_km=starting_radius,
        notified_count=len(newly_notified),
    )
    return RaiseRequestResult(request=req, notified_hospitals=newly_notified)


async def process_radius_expansion_step(
    session: AsyncSession,
    *,
    request_id: UUID,
    expected_radius_km: float,
    dispatcher: NotificationDispatcher,
    scheduler: ExpansionScheduler,
) -> ExpansionOutcome:
    """Expand an open request to the next radius ring or mark expired at max radius."""
    req = (
        await session.execute(
            select(Request).where(Request.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()

    if req is None:
        logger.warning("expansion_request_missing", request_id=str(request_id))
        return ExpansionOutcome(action="missing")

    if req.status != RequestStatus.OPEN:
        logger.info(
            "expansion_stopped_non_open",
            request_id=str(request_id),
            status=req.status.value,
        )
        return ExpansionOutcome(action=f"stopped_{req.status.value}")

    if req.current_radius_km != expected_radius_km:
        logger.info(
            "expansion_stale_or_retried_noop",
            request_id=str(request_id),
            expected_radius_km=expected_radius_km,
            actual_radius_km=req.current_radius_km,
        )
        return ExpansionOutcome(action="stale_noop")

    requester, req_lat, req_lon = await _get_hospital_with_coords(
        session, req.hospital_id
    )
    next_radius = get_next_radius_km(req.current_radius_km)

    if next_radius is None:
        req.status = RequestStatus.EXPIRED
        await record_audit_event(
            session,
            entity_type="request",
            entity_id=req.id,
            event_type=AuditEventType.EXPIRED,
            payload={"final_radius_km": req.current_radius_km},
        )
        await session.commit()

        await dispatcher.dispatch_hospital_alert(
            hospital_id=requester.id,
            phone_contact=requester.contact,
            payload=NotificationPayload(
                event_type="request_expired",
                request_id=req.id,
                hospital_id=requester.id,
                resource_type=req.resource_type.value,
                resource_name=req.resource_name,
                quantity=req.quantity,
                urgency=req.urgency.value,
                current_radius_km=req.current_radius_km,
                message=(
                    f"Request for {req.quantity}x {req.resource_name} expired "
                    f"at {req.current_radius_km} km with no acceptance."
                ),
            ),
        )
        await dispatcher.broadcast_feed_event(
            _build_feed_event("feed_request_expired", req, hospital_name=requester.name),
            exclude_hospital_ids={requester.id},
        )
        logger.info(
            "request_expired_at_max_radius",
            request_id=str(req.id),
            final_radius_km=req.current_radius_km,
        )
        return ExpansionOutcome(action="expired")

    previous_radius = req.current_radius_km
    req.current_radius_km = next_radius

    await record_audit_event(
        session,
        entity_type="request",
        entity_id=req.id,
        event_type=AuditEventType.RADIUS_EXPANDED,
        payload={
            "from_radius_km": previous_radius,
            "to_radius_km": next_radius,
        },
    )

    candidates = await find_hospitals_within_km(
        session,
        latitude=req_lat,
        longitude=req_lon,
        radius_km=next_radius,
        verified_only=True,
        exclude_hospital_id=requester.id,
    )
    newly_notified = await _filter_and_record_new_notifications(
        session,
        request_id=req.id,
        radius_km=next_radius,
        candidates=candidates,
    )

    await record_audit_event(
        session,
        entity_type="request",
        entity_id=req.id,
        event_type=AuditEventType.NOTIFIED,
        payload={
            "radius_km": next_radius,
            "notified_count": len(newly_notified),
            "hospital_ids": [str(item.hospital.id) for item in newly_notified],
        },
    )

    await session.commit()

    await _dispatch_ring_alerts(
        dispatcher,
        request=req,
        targets=newly_notified,
        event_type="request_alert",
        requester_hospital=requester,
    )
    notified_ids = set(
        (
            await session.scalars(
                select(RequestNotification.hospital_id).where(
                    RequestNotification.request_id == req.id
                )
            )
        ).all()
    )
    await dispatcher.broadcast_feed_event(
        _build_feed_event("feed_request_updated", req, hospital_name=requester.name),
        exclude_hospital_ids={requester.id, *notified_ids},
    )

    scheduler.schedule_expansion(
        request_id=req.id,
        expected_radius_km=next_radius,
        countdown_seconds=get_timeout_seconds(req.urgency),
    )
    BROADCAST_RADIUS_EXPANSIONS_TOTAL.inc()

    logger.info(
        "request_radius_expanded",
        request_id=str(req.id),
        from_radius_km=previous_radius,
        to_radius_km=next_radius,
        newly_notified_count=len(newly_notified),
    )
    return ExpansionOutcome(
        action="expanded",
        new_radius_km=next_radius,
        newly_notified_hospital_ids=[item.hospital.id for item in newly_notified],
    )


async def respond_to_request(
    session: AsyncSession,
    *,
    request_id: UUID,
    payload: RespondRequestPayload,
    dispatcher: NotificationDispatcher,
    scheduler: ExpansionScheduler | None = None,
) -> RequestResponse:
    """Record or edit an accept/decline response with row-level lock and idempotency."""
    req = (
        await session.execute(
            select(Request).where(Request.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError(f"Request '{request_id}' not found.")

    responder = await session.get(Hospital, payload.responding_hospital_id)
    if responder is None:
        raise NotFoundError(f"Hospital '{payload.responding_hospital_id}' not found.")
    if not responder.verified:
        raise ForbiddenError("Only verified hospitals can respond to requests.")
    if responder.id == req.hospital_id:
        raise DomainError("Requesting hospital cannot respond to its own request.", 400)

    existing_response = (
        await session.execute(
            select(RequestResponse).where(
                RequestResponse.request_id == request_id,
                RequestResponse.responding_hospital_id == responder.id,
            )
        )
    ).scalar_one_or_none()

    now = datetime.now(UTC)

    if req.status != RequestStatus.OPEN:
        if (
            req.status == RequestStatus.ACCEPTED
            and existing_response is not None
            and existing_response.status == ResponseStatus.ACCEPTED
        ):
            if payload.status == ResponseStatus.ACCEPTED:
                if (
                    existing_response.eta_minutes == payload.eta_minutes
                    and existing_response.note == payload.note
                ):
                    return existing_response
                existing_response.eta_minutes = payload.eta_minutes
                existing_response.note = payload.note
                existing_response.responded_at = now
                await record_audit_event(
                    session,
                    entity_type="request",
                    entity_id=req.id,
                    event_type=AuditEventType.ACCEPTED,
                    payload={
                        "responding_hospital_id": str(responder.id),
                        "eta_minutes": existing_response.eta_minutes,
                        "updated": True,
                    },
                )
                await session.commit()
                await session.refresh(existing_response)
                return existing_response

            # Accepting hospital changed its mind -> revert request to OPEN.
            existing_response.status = ResponseStatus.DECLINED
            existing_response.eta_minutes = None
            existing_response.note = payload.note
            existing_response.responded_at = now
            req.status = RequestStatus.OPEN
            await record_audit_event(
                session,
                entity_type="request",
                entity_id=req.id,
                event_type=AuditEventType.DECLINED,
                payload={
                    "responding_hospital_id": str(responder.id),
                    "note": existing_response.note,
                    "reverted_from_accepted": True,
                },
            )
            requester = await session.get(Hospital, req.hospital_id)
            await session.commit()
            await session.refresh(existing_response)

            if scheduler is not None:
                scheduler.schedule_expansion(
                    request_id=req.id,
                    expected_radius_km=req.current_radius_km,
                    countdown_seconds=get_timeout_seconds(req.urgency),
                )
            if requester is not None:
                await dispatcher.dispatch_hospital_alert(
                    hospital_id=requester.id,
                    phone_contact=requester.contact,
                    payload=NotificationPayload(
                        event_type="request_reopened",
                        request_id=req.id,
                        hospital_id=requester.id,
                        resource_type=req.resource_type.value,
                        resource_name=req.resource_name,
                        quantity=req.quantity,
                        urgency=req.urgency.value,
                        current_radius_km=req.current_radius_km,
                        message=(
                            f"{responder.name} withdrew acceptance for {req.quantity}x "
                            f"{req.resource_name}; request is open again."
                        ),
                    ),
                )
            await dispatcher.broadcast_feed_event(
                _build_feed_event(
                    "feed_request_updated",
                    req,
                    hospital_name=requester.name if requester is not None else None,
                ),
                exclude_hospital_ids={req.hospital_id},
            )
            return existing_response

        if req.status == RequestStatus.ACCEPTED and payload.status == ResponseStatus.ACCEPTED:
            raise ConflictError("Request has already been accepted by another hospital.")

        raise ConflictError(f"Cannot respond to request in status '{req.status.value}'.")

    if existing_response is not None and existing_response.status == payload.status:
        if payload.status == ResponseStatus.DECLINED and payload.note != existing_response.note:
            existing_response.note = payload.note
            existing_response.responded_at = now
            await session.commit()
            await session.refresh(existing_response)
        return existing_response
    if existing_response is not None:
        existing_response.status = payload.status
        existing_response.eta_minutes = (
            payload.eta_minutes if payload.status == ResponseStatus.ACCEPTED else None
        )
        existing_response.note = payload.note
        existing_response.responded_at = now
        response_row = existing_response
    else:
        response_row = RequestResponse(
            request_id=req.id,
            responding_hospital_id=responder.id,
            status=payload.status,
            eta_minutes=(
                payload.eta_minutes if payload.status == ResponseStatus.ACCEPTED else None
            ),
            note=payload.note,
            responded_at=now,
        )
        session.add(response_row)
        await session.flush()

    if payload.status == ResponseStatus.ACCEPTED:
        req.status = RequestStatus.ACCEPTED
        await record_audit_event(
            session,
            entity_type="request",
            entity_id=req.id,
            event_type=AuditEventType.ACCEPTED,
            payload={
                "responding_hospital_id": str(responder.id),
                "eta_minutes": response_row.eta_minutes,
            },
        )
        requester = await session.get(Hospital, req.hospital_id)
        await session.commit()
        await session.refresh(response_row)

        if requester is not None:
            await dispatcher.dispatch_hospital_alert(
                hospital_id=requester.id,
                phone_contact=requester.contact,
                payload=NotificationPayload(
                    event_type="request_accepted",
                    request_id=req.id,
                    hospital_id=requester.id,
                    resource_type=req.resource_type.value,
                    resource_name=req.resource_name,
                    quantity=req.quantity,
                    urgency=req.urgency.value,
                    current_radius_km=req.current_radius_km,
                    message=(
                        f"{responder.name} accepted request for {req.quantity}x "
                        f"{req.resource_name} (ETA {response_row.eta_minutes} min)."
                    ),
                    extra={
                        "responding_hospital_id": str(responder.id),
                        "eta_minutes": response_row.eta_minutes,
                    },
                ),
            )
        await dispatcher.broadcast_feed_event(
            _build_feed_event(
                "feed_request_updated",
                req,
                hospital_name=requester.name if requester is not None else None,
                extra={
                    "responding_hospital_id": str(responder.id),
                    "eta_minutes": response_row.eta_minutes,
                },
            ),
            exclude_hospital_ids={req.hospital_id},
        )
    else:
        await record_audit_event(
            session,
            entity_type="request",
            entity_id=req.id,
            event_type=AuditEventType.DECLINED,
            payload={
                "responding_hospital_id": str(responder.id),
                "note": response_row.note,
            },
        )
        await session.commit()
        await session.refresh(response_row)

    logger.info(
        "request_response_recorded",
        request_id=str(req.id),
        responding_hospital_id=str(responder.id),
        status=response_row.status.value,
    )
    return response_row


async def close_request(
    session: AsyncSession,
    *,
    request_id: UUID,
    payload: CloseRequestPayload,
    dispatcher: NotificationDispatcher | None = None,
) -> Request:
    """Close an open or accepted request on behalf of the requesting hospital."""
    req = (
        await session.execute(
            select(Request).where(Request.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        raise NotFoundError(f"Request '{request_id}' not found.")
    if req.hospital_id != payload.hospital_id:
        raise ForbiddenError("Only the requesting hospital can close this request.")
    if req.status == RequestStatus.CLOSED:
        return req
    if req.status == RequestStatus.EXPIRED:
        raise ConflictError("Expired request cannot be closed.")

    req.status = RequestStatus.CLOSED
    await record_audit_event(
        session,
        entity_type="request",
        entity_id=req.id,
        event_type=AuditEventType.CLOSED,
        payload={"closed_by_hospital_id": str(payload.hospital_id)},
    )
    await session.commit()
    await session.refresh(req)
    if dispatcher is not None:
        await dispatcher.broadcast_feed_event(
            _build_feed_event("feed_request_closed", req),
            exclude_hospital_ids={payload.hospital_id},
        )
    logger.info("request_closed", request_id=str(req.id))
    return req
