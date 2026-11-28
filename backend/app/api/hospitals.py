"""Hospital listing and spatial lookup endpoints protected by JWT + SMART scopes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from geoalchemy2 import Geometry
from geoalchemy2.functions import ST_X, ST_Y
from sqlalchemy import cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import AuthenticatedUser, UserRole, require_access
from app.models.hospital import Hospital
from app.schemas.hospital import HospitalNearbyOut, HospitalOut
from app.services.hospital_geo import find_hospitals_within_km

router = APIRouter()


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
