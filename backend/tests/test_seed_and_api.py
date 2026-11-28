"""Tests for Delhi-NCR hospital seed script, /health, and /api/v1/hospitals/nearby."""

import httpx
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.models import Hospital
from app.services.seed import DELHI_NCR_HOSPITALS, seed_hospitals
from main import create_app


async def test_seed_hospitals_creates_20_delhi_ncr_hospitals_idempotently(
    db_session: AsyncSession,
) -> None:
    """Seed script populates 20 Delhi-NCR hospitals and does not duplicate on rerun."""
    assert len(DELHI_NCR_HOSPITALS) == 20

    # Ensure clean baseline inside the rolled-back transaction
    existing_count = await db_session.scalar(select(func.count()).select_from(Hospital))
    assert existing_count is not None

    # First seed inserts any missing ones; second seed inserts 0
    await seed_hospitals(db_session)
    second_inserted = await seed_hospitals(db_session)
    assert second_inserted == 0

    seeded_regs = [spec.registration_no for spec in DELHI_NCR_HOSPITALS]
    matched_count = await db_session.scalar(
        select(func.count())
        .select_from(Hospital)
        .where(Hospital.registration_no.in_(seeded_regs))
    )
    assert matched_count == 20


async def test_health_endpoint_reports_ok_with_live_postgis_and_redis(
    test_settings,
) -> None:
    """GET /health returns 200 with PostGIS and Redis up."""
    app = create_app(test_settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["data_residency_region"] == "ap-south-1"
    assert body["postgis"]["status"] == "up"
    assert "PostGIS" in body["postgis"]["detail"]
    assert body["redis"]["status"] == "up"


async def test_health_endpoint_returns_503_when_dependencies_down(
    test_settings,
    monkeypatch,
) -> None:
    """GET /health returns 503 degraded when PostGIS or Redis is unreachable."""

    class BrokenAsyncSession:
        async def execute(self, *_args, **_kwargs):
            raise SQLAlchemyError("db down")

    class BrokenAsyncRedis:
        async def ping(self):
            raise RedisError("redis down")

        async def aclose(self):
            return None

    async def _broken_db():
        yield BrokenAsyncSession()

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _broken_db
    monkeypatch.setattr(
        "app.api.health.Redis.from_url",
        lambda *_args, **_kwargs: BrokenAsyncRedis(),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["postgis"]["status"] == "down"
    assert body["redis"]["status"] == "down"


async def test_nearby_hospitals_endpoint_returns_sorted_delhi_ncr_results(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """GET /api/v1/hospitals/nearby returns hospitals within radius ordered by distance."""
    from app.core.scopes import SmartScope
    from app.core.security import UserRole, get_jwt_verifier

    await seed_hospitals(db_session)

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        unauth = await client.get(
            "/api/v1/hospitals/nearby",
            params={"lat": 28.5672, "lon": 77.2100, "radius_km": 5.0},
        )
        assert unauth.status_code == 401

        # Query within 5 km of AIIMS Delhi (28.5672, 77.2100)
        resp = await client.get(
            "/api/v1/hospitals/nearby",
            params={"lat": 28.5672, "lon": 77.2100, "radius_km": 5.0},
            headers=headers,
        )

    assert resp.status_code == 200
    hospitals = resp.json()
    assert len(hospitals) >= 3
    names = [h["name"] for h in hospitals]
    assert "AIIMS Delhi Trauma & Oncology Wing (Demo)" in names
    assert "Safdarjung Regional Medical Centre (Demo)" in names
    assert "Max Super Speciality Saket (Demo)" in names
    assert "Medanta The Medicity Gurugram (Demo)" not in names
    assert all(h["distance_km"] <= 5.0 for h in hospitals)
    distances = [h["distance_km"] for h in hospitals]
    assert distances == sorted(distances)
