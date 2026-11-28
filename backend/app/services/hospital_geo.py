"""PostGIS geospatial query services for hospitals."""

from dataclasses import dataclass
from uuid import UUID

from geoalchemy2 import Geometry
from geoalchemy2.functions import ST_X, ST_Y, ST_Distance, ST_DWithin, ST_GeogFromText
from sqlalchemy import cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.hospital import Hospital


@dataclass(frozen=True)
class NearbyHospitalResult:
    """Hospital ORM instance enriched with extracted coordinates and distance."""

    hospital: Hospital
    latitude: float
    longitude: float
    distance_km: float


async def find_hospitals_within_km(
    session: AsyncSession,
    *,
    latitude: float,
    longitude: float,
    radius_km: float,
    verified_only: bool = False,
    exclude_hospital_id: UUID | None = None,
) -> list[NearbyHospitalResult]:
    """Return hospitals within `radius_km` of `(latitude, longitude)` sorted nearest-first.

    Uses PostGIS `ST_DWithin` over `geography(Point, 4326)` so the GIST spatial index
    on `hospitals.location` is utilized and distances are true geodesic meters.
    """
    if radius_km <= 0:
        raise ValueError("radius_km must be positive.")

    radius_meters = radius_km * 1000.0
    origin = ST_GeogFromText(f"SRID=4326;POINT({longitude} {latitude})")
    distance_m_expr = ST_Distance(Hospital.location, origin).label("distance_meters")
    geom_expr = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))

    stmt = (
        select(
            Hospital,
            ST_Y(geom_expr).label("latitude"),
            ST_X(geom_expr).label("longitude"),
            distance_m_expr,
        )
        .where(ST_DWithin(Hospital.location, origin, radius_meters))
        .order_by(distance_m_expr.asc())
    )

    if verified_only:
        stmt = stmt.where(Hospital.verified.is_(True))

    if exclude_hospital_id is not None:
        stmt = stmt.where(Hospital.id != exclude_hospital_id)

    rows = (await session.execute(stmt)).all()
    return [
        NearbyHospitalResult(
            hospital=row.Hospital,
            latitude=float(row.latitude),
            longitude=float(row.longitude),
            distance_km=round(float(row.distance_meters) / 1000.0, 3),
        )
        for row in rows
    ]
