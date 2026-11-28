"""Tests for SQLAlchemy 2.0 async models, GIST index, and PostGIS spatial queries."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditEvent,
    Hospital,
    HospitalUser,
    HospitalUserRole,
    Patient,
    Request,
    RequestResponse,
    RequestStatus,
    RequestUrgency,
    ResourceType,
    ResponseStatus,
)
from app.services.hospital_geo import find_hospitals_within_km


async def _add_hospital(
    session: AsyncSession,
    *,
    name: str,
    lat: float,
    lon: float,
    verified: bool = True,
) -> Hospital:
    """Insert a hospital at `(lat, lon)` for spatial and FK tests."""
    hospital = Hospital(
        name=name,
        registration_no=f"TEST-REG-{uuid4().hex[:10]}",
        location=f"SRID=4326;POINT({lon} {lat})",
        address="Delhi-NCR Test Address",
        verified=verified,
        contact="+91-11-40000000",
    )
    session.add(hospital)
    await session.flush()
    return hospital


async def test_schema_tables_and_gist_index_exist(db_session: AsyncSession) -> None:
    """Verify Alembic created all 6 tables and the GIST index on hospitals.location."""
    tables_res = await db_session.execute(
        text(
            """
            SELECT tablename
            FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename IN (
                'hospitals',
                'hospital_users',
                'patients',
                'requests',
                'request_responses',
                'audit_events'
              )
            """
        )
    )
    table_names = {row[0] for row in tables_res.all()}
    assert table_names == {
        "hospitals",
        "hospital_users",
        "patients",
        "requests",
        "request_responses",
        "audit_events",
    }

    gist_res = await db_session.execute(
        text(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = 'public'
              AND tablename = 'hospitals'
              AND indexname = 'ix_hospitals_location_gist'
            """
        )
    )
    index_row = gist_res.one_or_none()
    assert index_row is not None
    assert "using gist" in index_row[1].lower()


async def test_postgis_hospitals_within_x_km_query(db_session: AsyncSession) -> None:
    """Prove PostGIS ST_DWithin finds hospitals within X km sorted by geodesic distance."""
    # Clear any seeded hospitals inside this rolled-back test transaction for exact counts.
    await db_session.execute(text("DELETE FROM fhir_resources"))
    await db_session.execute(text("DELETE FROM patient_reports"))
    await db_session.execute(text("DELETE FROM patient_link_requests"))
    await db_session.execute(text("DELETE FROM patient_consents"))
    await db_session.execute(text("DELETE FROM request_notifications"))
    await db_session.execute(text("DELETE FROM request_responses"))
    await db_session.execute(text("DELETE FROM requests"))
    await db_session.execute(text("DELETE FROM hospital_users"))
    await db_session.execute(text("DELETE FROM hospitals"))

    # Origin: AIIMS Delhi (28.5672, 77.2100)
    aiims = await _add_hospital(
        db_session,
        name="AIIMS Delhi",
        lat=28.5672,
        lon=77.2100,
        verified=True,
    )
    # ~0.42 km away
    safdarjung = await _add_hospital(
        db_session,
        name="Safdarjung Hospital",
        lat=28.5681,
        lon=77.2058,
        verified=True,
    )
    # ~4.4 km away
    max_saket = await _add_hospital(
        db_session,
        name="Max Saket",
        lat=28.5276,
        lon=77.2119,
        verified=True,
    )
    # ~4.45 km away, unverified
    unverified_clinic = await _add_hospital(
        db_session,
        name="Unverified Clinic South",
        lat=28.5280,
        lon=77.2150,
        verified=False,
    )
    # ~21.8 km away
    medanta_gurugram = await _add_hospital(
        db_session,
        name="Medanta Gurugram",
        lat=28.4395,
        lon=77.0406,
        verified=True,
    )

    # 1. Within 2 km of AIIMS -> AIIMS and Safdarjung, nearest-first
    within_2km = await find_hospitals_within_km(
        db_session,
        latitude=28.5672,
        longitude=77.2100,
        radius_km=2.0,
    )
    assert [r.hospital.id for r in within_2km] == [aiims.id, safdarjung.id]
    assert within_2km[0].distance_km == 0.0
    assert 0.3 <= within_2km[1].distance_km <= 0.6

    # 2. Within 10 km excluding AIIMS and verified_only -> Safdarjung, Max Saket
    within_10km_verified = await find_hospitals_within_km(
        db_session,
        latitude=28.5672,
        longitude=77.2100,
        radius_km=10.0,
        verified_only=True,
        exclude_hospital_id=aiims.id,
    )
    assert [r.hospital.id for r in within_10km_verified] == [safdarjung.id, max_saket.id]
    assert unverified_clinic.id not in {r.hospital.id for r in within_10km_verified}

    # 3. Expand radius to 25 km -> includes Medanta Gurugram
    within_25km = await find_hospitals_within_km(
        db_session,
        latitude=28.5672,
        longitude=77.2100,
        radius_km=25.0,
    )
    assert medanta_gurugram.id in {r.hospital.id for r in within_25km}
    distances = [r.distance_km for r in within_25km]
    assert distances == sorted(distances)


async def test_core_tables_roundtrip_and_constraints(db_session: AsyncSession) -> None:
    """Verify hospital_users, patients, requests, request_responses, and audit_events."""
    req_hosp = await _add_hospital(
        db_session,
        name="Origin Hospital",
        lat=28.6139,
        lon=77.2090,
    )
    resp_hosp = await _add_hospital(
        db_session,
        name="Responder Hospital",
        lat=28.6200,
        lon=77.2150,
    )

    staff_user = HospitalUser(
        hospital_id=req_hosp.id,
        email=f"pharmacist-{uuid4().hex[:6]}@medilink.in",
        role=HospitalUserRole.STAFF,
        keycloak_sub=f"kc-staff-{uuid4().hex[:8]}",
    )
    patient = Patient(
        abha_id=None,
        name="Aarav Sharma",
        phone="+91-9810000000",
        keycloak_sub=f"kc-patient-{uuid4().hex[:8]}",
    )
    req = Request(
        hospital_id=req_hosp.id,
        resource_type=ResourceType.MEDICINE,
        resource_name="Docetaxel 80mg",
        quantity=4,
        urgency=RequestUrgency.CRITICAL,
        status=RequestStatus.OPEN,
        current_radius_km=5.0,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    db_session.add_all([staff_user, patient, req])
    await db_session.flush()

    # Rule #2 check: requests table must not contain patient identity columns.
    request_columns = set(Request.__table__.columns.keys())
    assert "patient_id" not in request_columns
    assert "patient_name" not in request_columns
    assert "abha_id" not in request_columns

    response = RequestResponse(
        request_id=req.id,
        responding_hospital_id=resp_hosp.id,
        status=ResponseStatus.ACCEPTED,
        eta_minutes=25,
        note="4 vials reserved for dispatch.",
    )
    audit = AuditEvent(
        entity_type="request",
        entity_id=req.id,
        event_type="REQUEST_CREATED",
        payload_json={"resource_type": "medicine", "radius_km": 5.0},
        chain_tx_hash=None,
    )
    db_session.add_all([response, audit])
    await db_session.flush()

    assert staff_user.id is not None
    assert patient.abha_id is None
    assert response.id is not None
    assert audit.chain_tx_hash is None


async def test_request_rejects_non_positive_quantity(db_session: AsyncSession) -> None:
    """CheckConstraint rejects requests with quantity <= 0."""
    hosp = await _add_hospital(db_session, name="Test Hosp", lat=28.60, lon=77.20)
    bad_req = Request(
        hospital_id=hosp.id,
        resource_type=ResourceType.BLOOD,
        resource_name="O-Negative Packed RBC",
        quantity=0,
        urgency=RequestUrgency.CRITICAL,
        status=RequestStatus.OPEN,
        current_radius_km=5.0,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add(bad_req)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
