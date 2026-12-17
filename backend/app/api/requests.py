"""REST API endpoints for requests protected by Keycloak JWT, RBAC, and SMART scopes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from geoalchemy2 import Geometry
from geoalchemy2.functions import ST_X, ST_Y, ST_Distance
from sqlalchemy import cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import AuthenticatedUser, UserRole, require_access
from app.models.audit_event import AuditEvent
from app.models.hospital import Hospital
from app.models.request import Request, RequestStatus, RequestUrgency, ResourceType
from app.models.request_notification import RequestNotification
from app.models.request_response import RequestResponse
from app.schemas.request import (
    CloseRequestPayload,
    CreateRequestPayload,
    NotifiedHospitalOut,
    RequestCreatedOut,
    RequestDetailOut,
    RequestOut,
    RequestResponseOut,
    RequestSummaryOut,
    RespondRequestPayload,
)
from app.services.broadcast import (
    CeleryExpansionScheduler,
    DomainError,
    ExpansionScheduler,
    close_request,
    raise_request,
    respond_to_request,
)
from app.services.notifications import NotificationDispatcher, get_notification_dispatcher

router = APIRouter()

_HOSPITAL_ROLES = (
    UserRole.HOSPITAL_ADMIN,
    UserRole.HOSPITAL_STAFF,
    UserRole.EXTERNAL_HIS,
)


def get_dispatcher(
    settings: Annotated[Settings, Depends(get_settings)],
) -> NotificationDispatcher:
    """Provide NotificationDispatcher wired to configured Redis Pub/Sub URL."""
    return get_notification_dispatcher(redis_url=settings.REDIS_URL)


def get_scheduler() -> ExpansionScheduler:
    """Provide CeleryExpansionScheduler for delayed radius expansion jobs."""
    return CeleryExpansionScheduler()


def _enforce_hospital_ownership(user: AuthenticatedUser, target_hospital_id: UUID) -> None:
    """Ensure hospital-scoped tokens can only act on behalf of their own hospital."""
    if user.hospital_id is not None and user.hospital_id != target_hospital_id:
        raise HTTPException(
            status_code=403,
            detail="Token hospital_id does not match target hospital_id.",
        )


@router.get("", response_model=list[RequestSummaryOut])
async def list_requests_endpoint(
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_HOSPITAL_ROLES,
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    status: RequestStatus | None = None,
    urgency: RequestUrgency | None = None,
    resource_type: ResourceType | None = None,
    hospital_id: UUID | None = None,
    for_hospital_id: UUID | None = None,
    exclude_hospital_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RequestSummaryOut]:
    """List requests with optional filters and PostGIS distance from `for_hospital_id`."""
    distance_expr = literal(None).label("distance_meters")
    if for_hospital_id is not None:
        ref_loc_subq = (
            select(Hospital.location)
            .where(Hospital.id == for_hospital_id)
            .scalar_subquery()
        )
        distance_expr = ST_Distance(Hospital.location, ref_loc_subq).label("distance_meters")

    response_count_subq = (
        select(func.count(RequestResponse.id))
        .where(RequestResponse.request_id == Request.id)
        .correlate(Request)
        .scalar_subquery()
    )

    my_resp_status = literal(None).label("my_response_status")
    my_resp_eta = literal(None).label("my_eta_minutes")
    my_resp_note = literal(None).label("my_response_note")

    stmt = (
        select(
            Request,
            Hospital.name.label("hospital_name"),
            distance_expr,
            response_count_subq.label("response_count"),
            my_resp_status,
            my_resp_eta,
            my_resp_note,
        )
        .join(Hospital, Hospital.id == Request.hospital_id)
        .order_by(Request.created_at.desc())
        .limit(limit)
    )

    if for_hospital_id is not None:
        stmt = (
            select(
                Request,
                Hospital.name.label("hospital_name"),
                distance_expr,
                response_count_subq.label("response_count"),
                RequestResponse.status.label("my_response_status"),
                RequestResponse.eta_minutes.label("my_eta_minutes"),
                RequestResponse.note.label("my_response_note"),
            )
            .join(Hospital, Hospital.id == Request.hospital_id)
            .outerjoin(
                RequestResponse,
                (RequestResponse.request_id == Request.id)
                & (RequestResponse.responding_hospital_id == for_hospital_id),
            )
            .order_by(Request.created_at.desc())
            .limit(limit)
        )

    if status is not None:
        stmt = stmt.where(Request.status == status)
    if urgency is not None:
        stmt = stmt.where(Request.urgency == urgency)
    if resource_type is not None:
        stmt = stmt.where(Request.resource_type == resource_type)
    if hospital_id is not None:
        stmt = stmt.where(Request.hospital_id == hospital_id)
    if exclude_hospital_id is not None:
        stmt = stmt.where(Request.hospital_id != exclude_hospital_id)

    rows = (await db.execute(stmt)).all()
    return [
        RequestSummaryOut(
            id=row.Request.id,
            hospital_id=row.Request.hospital_id,
            hospital_name=row.hospital_name,
            resource_type=row.Request.resource_type,
            resource_name=row.Request.resource_name,
            quantity=row.Request.quantity,
            urgency=row.Request.urgency,
            status=row.Request.status,
            current_radius_km=row.Request.current_radius_km,
            created_at=row.Request.created_at,
            expires_at=row.Request.expires_at,
            distance_km=(
                round(float(row.distance_meters) / 1000.0, 2)
                if row.distance_meters is not None
                else None
            ),
            response_count=int(row.response_count or 0),
            my_response_status=row.my_response_status,
            my_eta_minutes=row.my_eta_minutes,
            my_response_note=row.my_response_note,
        )
        for row in rows
    ]


@router.post("", response_model=RequestCreatedOut, status_code=201)
async def create_request_endpoint(
    payload: CreateRequestPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    dispatcher: Annotated[NotificationDispatcher, Depends(get_dispatcher)],
    scheduler: Annotated[ExpansionScheduler, Depends(get_scheduler)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_HOSPITAL_ROLES,
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> RequestCreatedOut:
    """Raise an emergency resource request and broadcast to initial radius."""
    _enforce_hospital_ownership(user, payload.hospital_id)
    try:
        result = await raise_request(
            db,
            payload=payload,
            dispatcher=dispatcher,
            scheduler=scheduler,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    req = result.request
    return RequestCreatedOut(
        id=req.id,
        hospital_id=req.hospital_id,
        resource_type=req.resource_type,
        resource_name=req.resource_name,
        quantity=req.quantity,
        urgency=req.urgency,
        status=req.status,
        current_radius_km=req.current_radius_km,
        created_at=req.created_at,
        expires_at=req.expires_at,
        notified_hospital_count=len(result.notified_hospitals),
    )


@router.get("/{request_id}", response_model=RequestDetailOut)
async def get_request_detail_endpoint(
    request_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_HOSPITAL_ROLES,
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> RequestDetailOut:
    """Return a request along with coordinates, notified hospitals, responses, and audit trail."""
    req_geom = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    req_row = (
        await db.execute(
            select(
                Request,
                Hospital.name.label("hospital_name"),
                Hospital.location.label("hospital_location"),
                ST_Y(req_geom).label("hospital_latitude"),
                ST_X(req_geom).label("hospital_longitude"),
            )
            .join(Hospital, Hospital.id == Request.hospital_id)
            .where(Request.id == request_id)
        )
    ).one_or_none()
    if req_row is None:
        raise HTTPException(status_code=404, detail=f"Request '{request_id}' not found.")

    req: Request = req_row.Request
    target_geom = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    notified_rows = (
        await db.execute(
            select(
                RequestNotification,
                Hospital.name.label("hospital_name"),
                ST_Y(target_geom).label("latitude"),
                ST_X(target_geom).label("longitude"),
                ST_Distance(Hospital.location, req_row.hospital_location).label(
                    "distance_meters"
                ),
            )
            .join(Hospital, Hospital.id == RequestNotification.hospital_id)
            .where(RequestNotification.request_id == request_id)
            .order_by(RequestNotification.notified_at.asc())
        )
    ).all()

    responses = (
        await db.scalars(
            select(RequestResponse)
            .where(RequestResponse.request_id == request_id)
            .order_by(RequestResponse.responded_at.asc())
        )
    ).all()
    audits = (
        await db.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.entity_type == "request",
                AuditEvent.entity_id == request_id,
            )
            .order_by(AuditEvent.created_at.asc())
        )
    ).all()

    return RequestDetailOut(
        id=req.id,
        hospital_id=req.hospital_id,
        hospital_name=req_row.hospital_name,
        hospital_latitude=float(req_row.hospital_latitude),
        hospital_longitude=float(req_row.hospital_longitude),
        resource_type=req.resource_type,
        resource_name=req.resource_name,
        quantity=req.quantity,
        urgency=req.urgency,
        status=req.status,
        current_radius_km=req.current_radius_km,
        created_at=req.created_at,
        expires_at=req.expires_at,
        notified_hospitals=[
            NotifiedHospitalOut(
                hospital_id=row.RequestNotification.hospital_id,
                name=row.hospital_name,
                latitude=float(row.latitude),
                longitude=float(row.longitude),
                radius_km=row.RequestNotification.radius_km,
                distance_km=round(float(row.distance_meters) / 1000.0, 2),
                notified_at=row.RequestNotification.notified_at,
            )
            for row in notified_rows
        ],
        responses=list(responses),
        audit_events=list(audits),
    )


@router.post("/{request_id}/respond", response_model=RequestResponseOut)
async def respond_request_endpoint(
    request_id: UUID,
    payload: RespondRequestPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    dispatcher: Annotated[NotificationDispatcher, Depends(get_dispatcher)],
    scheduler: Annotated[ExpansionScheduler, Depends(get_scheduler)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_HOSPITAL_ROLES,
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> RequestResponseOut:
    """Accept, decline, or edit a hospital's response (with ETA/note)."""
    _enforce_hospital_ownership(user, payload.responding_hospital_id)
    try:
        response_row = await respond_to_request(
            db,
            request_id=request_id,
            payload=payload,
            dispatcher=dispatcher,
            scheduler=scheduler,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return RequestResponseOut.model_validate(response_row)


@router.post("/{request_id}/close", response_model=RequestOut)
async def close_request_endpoint(
    request_id: UUID,
    payload: CloseRequestPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    dispatcher: Annotated[NotificationDispatcher, Depends(get_dispatcher)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_HOSPITAL_ROLES,
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> RequestOut:
    """Close an open or accepted request on behalf of the requesting hospital."""
    _enforce_hospital_ownership(user, payload.hospital_id)
    try:
        req = await close_request(
            db,
            request_id=request_id,
            payload=payload,
            dispatcher=dispatcher,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return RequestOut.model_validate(req)
