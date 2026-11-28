"""Hospital registration, listing, dev auth, and spatial lookup endpoints."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from geoalchemy2 import Geometry
from geoalchemy2.elements import WKTElement
from geoalchemy2.functions import ST_X, ST_Y
from sqlalchemy import cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import (
    AuthenticatedUser,
    UserRole,
    get_oauth_signing_key_manager,
    require_access,
)
from app.models.hospital import Hospital
from app.models.hospital_user import HospitalUser, HospitalUserRole
from app.schemas.hospital import (
    HospitalAuthResponse,
    HospitalDevLoginPayload,
    HospitalNearbyOut,
    HospitalOut,
    HospitalRegisterPayload,
)
from app.services.audit import record_audit_event
from app.services.hospital_geo import find_hospitals_within_km

router = APIRouter()

_HOSPITAL_DEFAULT_SCOPES = [
    SmartScope.HOSPITAL_REQUEST_READ.value,
    SmartScope.HOSPITAL_REQUEST_WRITE.value,
]


async def _fetch_hospitals_out(
    db: AsyncSession,
    *,
    verified_only: bool,
) -> list[HospitalOut]:
    """Fetch hospitals with extracted WGS84 latitude/longitude ordered by name."""
    geom_expr = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    stmt = select(
        Hospital,
        ST_Y(geom_expr).label("latitude"),
        ST_X(geom_expr).label("longitude"),
    ).order_by(Hospital.name.asc())

    if verified_only:
        stmt = stmt.where(Hospital.verified.is_(True))

    rows = (await db.execute(stmt)).all()
    return [
        HospitalOut(
            id=row.Hospital.id,
            name=row.Hospital.name,
            registration_no=row.Hospital.registration_no,
            address=row.Hospital.address,
            verified=row.Hospital.verified,
            contact=row.Hospital.contact,
            latitude=float(row.latitude),
            longitude=float(row.longitude),
            created_at=row.Hospital.created_at,
        )
        for row in rows
    ]


def _issue_hospital_session_response(
    *,
    hospital_out: HospitalOut,
    sub: str,
    email: str,
    roles: list[str],
    settings: Settings,
) -> HospitalAuthResponse:
    """Mint a short-lived RS256 Bearer token bound to a hospital node."""
    ttl = min(settings.ACCESS_TOKEN_TTL_SECONDS, settings.MAX_TOKEN_TTL_SECONDS)
    key_mgr = get_oauth_signing_key_manager(settings)
    token = key_mgr.issue_hospital_staff_token(
        issuer=settings.oauth_issuer,
        audience=settings.KEYCLOAK_AUDIENCE,
        sub=sub,
        email=email,
        hospital_id=hospital_out.id,
        roles=roles,
        scopes=_HOSPITAL_DEFAULT_SCOPES,
        ttl_seconds=ttl,
    )
    return HospitalAuthResponse(
        hospital=hospital_out,
        access_token=token,
        expires_in=ttl,
        email=email,
    )


@router.get("/directory", response_model=list[HospitalOut])
async def list_public_hospital_directory(
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[HospitalOut]:
    """Return verified hospitals for the local dev sign-in selector (disabled in production)."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use Keycloak OAuth 2.0 Authorization Code + PKCE in production.",
        )
    return await _fetch_hospitals_out(db, verified_only=True)


@router.post("/register", response_model=HospitalAuthResponse, status_code=201)
async def register_hospital(
    payload: HospitalRegisterPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HospitalAuthResponse:
    """Register a new hospital node and initial admin account, returning an active session."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Self-service registration with instant token issuance is disabled in production."
            ),
        )

    reg_no = payload.registration_no.strip()
    existing_hospital = (
        await db.scalars(select(Hospital).where(Hospital.registration_no == reg_no))
    ).one_or_none()
    if existing_hospital is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Hospital with registration_no '{reg_no}' is already registered.",
        )

    existing_user = (
        await db.scalars(
            select(HospitalUser).where(HospitalUser.email == payload.admin_email)
        )
    ).one_or_none()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{payload.admin_email}' is already registered to a hospital.",
        )

    hospital = Hospital(
        name=payload.name.strip(),
        registration_no=reg_no,
        location=WKTElement(f"POINT({payload.longitude} {payload.latitude})", srid=4326),
        address=payload.address.strip(),
        verified=True,
        contact=payload.contact.strip(),
    )
    db.add(hospital)
    await db.flush()

    sub = f"local-hosp-{uuid4().hex[:12]}"
    staff_user = HospitalUser(
        hospital_id=hospital.id,
        email=payload.admin_email,
        role=HospitalUserRole.ADMIN,
        keycloak_sub=sub,
    )
    db.add(staff_user)

    await record_audit_event(
        db,
        entity_type="hospital",
        entity_id=hospital.id,
        event_type="hospital_registered",
        payload={
            "hospital_id": str(hospital.id),
            "registration_no": reg_no,
            "admin_email": payload.admin_email,
        },
    )
    await db.commit()
    await db.refresh(hospital)

    hospital_out = HospitalOut(
        id=hospital.id,
        name=hospital.name,
        registration_no=hospital.registration_no,
        address=hospital.address,
        verified=hospital.verified,
        contact=hospital.contact,
        latitude=payload.latitude,
        longitude=payload.longitude,
        created_at=hospital.created_at,
    )
    return _issue_hospital_session_response(
        hospital_out=hospital_out,
        sub=sub,
        email=payload.admin_email,
        roles=[UserRole.HOSPITAL_ADMIN.value, UserRole.HOSPITAL_STAFF.value],
        settings=settings,
    )


@router.post("/auth/login", response_model=HospitalAuthResponse)
async def dev_hospital_login(
    payload: HospitalDevLoginPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HospitalAuthResponse:
    """Development hospital staff sign-in issuing a hospital-scoped RS256 Bearer token."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use Keycloak OAuth 2.0 Authorization Code + PKCE in production.",
        )

    geom_expr = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    row = (
        await db.execute(
            select(
                Hospital,
                ST_Y(geom_expr).label("latitude"),
                ST_X(geom_expr).label("longitude"),
            ).where(Hospital.id == payload.hospital_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hospital '{payload.hospital_id}' not found.",
        )
    hospital: Hospital = row.Hospital
    if not hospital.verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital is not verified yet.",
        )

    user_row = (
        await db.scalars(
            select(HospitalUser).where(HospitalUser.email == payload.email)
        )
    ).one_or_none()
    if user_row is not None and user_row.hospital_id != hospital.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{payload.email}' belongs to a different hospital.",
        )
    if user_row is None:
        user_row = HospitalUser(
            hospital_id=hospital.id,
            email=payload.email,
            role=HospitalUserRole.ADMIN,
            keycloak_sub=f"local-hosp-{uuid4().hex[:12]}",
        )
        db.add(user_row)
        await db.commit()
        await db.refresh(user_row)

    roles = (
        [UserRole.HOSPITAL_ADMIN.value, UserRole.HOSPITAL_STAFF.value]
        if user_row.role == HospitalUserRole.ADMIN
        else [UserRole.HOSPITAL_STAFF.value]
    )
    hospital_out = HospitalOut(
        id=hospital.id,
        name=hospital.name,
        registration_no=hospital.registration_no,
        address=hospital.address,
        verified=hospital.verified,
        contact=hospital.contact,
        latitude=float(row.latitude),
        longitude=float(row.longitude),
        created_at=hospital.created_at,
    )
    return _issue_hospital_session_response(
        hospital_out=hospital_out,
        sub=user_row.keycloak_sub,
        email=user_row.email,
        roles=roles,
        settings=settings,
    )


@router.get("", response_model=list[HospitalOut])
async def list_hospitals(
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    verified_only: bool = False,
) -> list[HospitalOut]:
    """Return registered hospitals with WGS84 coordinates ordered by name."""
    return await _fetch_hospitals_out(db, verified_only=verified_only)


@router.get("/nearby", response_model=list[HospitalNearbyOut])
async def list_nearby_hospitals(
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    lat: Annotated[float, Query(ge=-90.0, le=90.0)],
    lon: Annotated[float, Query(ge=-180.0, le=180.0)],
    radius_km: Annotated[float, Query(gt=0.0, le=500.0)] = 10.0,
    verified_only: bool = False,
) -> list[HospitalNearbyOut]:
    """Return hospitals within `radius_km` of `(lat, lon)` ordered by distance."""
    results = await find_hospitals_within_km(
        db,
        latitude=lat,
        longitude=lon,
        radius_km=radius_km,
        verified_only=verified_only,
    )
    return [
        HospitalNearbyOut(
            id=item.hospital.id,
            name=item.hospital.name,
            registration_no=item.hospital.registration_no,
            address=item.hospital.address,
            verified=item.hospital.verified,
            contact=item.hospital.contact,
            latitude=item.latitude,
            longitude=item.longitude,
            created_at=item.hospital.created_at,
            distance_km=item.distance_km,
        )
        for item in results
    ]
