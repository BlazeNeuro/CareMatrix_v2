"""Tests for Phase 4 patient-facing API endpoints and DPDP consent/residency rules."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.requests import get_dispatcher, get_scheduler
from app.core.config import get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import UserRole, get_jwt_verifier
from app.models import (
    AuditEvent,
    ConsentStatus,
    Hospital,
    Patient,
    PatientReport,
    RequestUrgency,
    ResourceType,
)
from app.services.notifications import (
    NotificationDispatcher,
    StubFCMProvider,
    StubMSG91Provider,
    get_ws_manager,
)
from main import create_app
from tests.test_broadcast_engine import RecordingScheduler


async def test_patient_otp_login_and_registration(
    test_settings,
    db_session: AsyncSession,
) -> None:
    """POST /patient/auth/login validates placeholder OTP and creates/returns patient."""

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        bad_resp = await client.post(
            "/patient/auth/login",
            json={"phone": "+919810000099", "otp": "000000", "name": "Meera Nair"},
        )
        assert bad_resp.status_code == 401

        ok_resp = await client.post(
            "/patient/auth/login",
            json={
                "phone": "+919810000099",
                "otp": "123456",
                "name": "Meera Nair",
                "abha_id": "12-3456-7890-1234",
            },
        )
        assert ok_resp.status_code == 200
        created = ok_resp.json()
        assert created["name"] == "Meera Nair"
        assert created["phone"] == "+919810000099"

        # Second login with same phone returns existing patient row
        repeat_resp = await client.post(
            "/patient/auth/login",
            json={"phone": "+919810000099", "otp": "123456"},
        )
        assert repeat_resp.status_code == 200
        assert repeat_resp.json()["id"] == created["id"]


async def test_patient_request_responses_choose_and_consent_revoke_flow(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Exercise GET responses, POST choose (with auto consent), and DELETE consent with JWTs."""
    await db_session.execute(text("DELETE FROM patient_request_choices"))
    await db_session.execute(text("DELETE FROM patient_consents"))
    await db_session.execute(text("DELETE FROM patient_reports"))
    await db_session.execute(text("DELETE FROM audit_events"))
    await db_session.execute(text("DELETE FROM request_notifications"))
    await db_session.execute(text("DELETE FROM request_responses"))
    await db_session.execute(text("DELETE FROM requests"))
    await db_session.execute(text("DELETE FROM patients"))
    await db_session.execute(text("DELETE FROM hospitals"))

    req_hosp = Hospital(
        name="Origin Hospital Delhi",
        registration_no=f"PAT-REQ-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Ansari Nagar, Delhi",
        verified=True,
        contact="+91-11-26588500",
    )
    acc_hosp = Hospital(
        name="Safdarjung Accept Hosp",
        registration_no=f"PAT-ACC-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2058 28.5681)",
        address="Ring Road, Delhi",
        verified=True,
        contact="+91-11-26707444",
    )
    dec_hosp = Hospital(
        name="Decline Clinic",
        registration_no=f"PAT-DEC-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2119 28.5276)",
        address="Saket, Delhi",
        verified=True,
        contact="+91-11-26515050",
    )
    patient = Patient(
        name="Rohan Verma",
        phone="+919810000001",
        abha_id="91-1111-2222-3333",
        keycloak_sub=f"kc-pat-{uuid4().hex[:8]}",
    )
    db_session.add_all([req_hosp, acc_hosp, dec_hosp, patient])
    await db_session.flush()

    dispatcher = NotificationDispatcher(
        ws_manager=get_ws_manager(),
        push_provider=StubFCMProvider(),
        sms_provider=StubMSG91Provider(),
        redis_url=None,
    )
    scheduler = RecordingScheduler()

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_scheduler] = lambda: scheduler
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    req_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_WRITE.value],
        hospital_id=req_hosp.id,
    )
    dec_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_WRITE.value],
        hospital_id=dec_hosp.id,
    )
    acc_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_WRITE.value],
        hospital_id=acc_hosp.id,
    )
    patient_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[
            SmartScope.PATIENT_REQUEST_READ.value,
            SmartScope.PATIENT_REQUEST_WRITE.value,
            SmartScope.PATIENT_CONSENT_READ.value,
            SmartScope.PATIENT_CONSENT_WRITE.value,
        ],
        patient_id=patient.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Hospital raises request
        req_resp = await client.post(
            "/requests",
            headers=req_headers,
            json={
                "hospital_id": str(req_hosp.id),
                "resource_type": ResourceType.MEDICINE.value,
                "resource_name": "Docetaxel 80mg",
                "quantity": 2,
                "urgency": RequestUrgency.CRITICAL.value,
            },
        )
        assert req_resp.status_code == 201
        request_id = req_resp.json()["id"]

        # 2. One hospital declines, one hospital accepts
        await client.post(
            f"/requests/{request_id}/respond",
            headers=dec_headers,
            json={
                "responding_hospital_id": str(dec_hosp.id),
                "status": "declined",
                "note": "Out of stock",
            },
        )
        await client.post(
            f"/requests/{request_id}/respond",
            headers=acc_headers,
            json={
                "responding_hospital_id": str(acc_hosp.id),
                "status": "accepted",
                "eta_minutes": 14,
                "note": "Ready at emergency pharmacy",
            },
        )

        # 3. Unauthenticated access rejected; authenticated patient sees accepting hospitals
        unauth_pat = await client.get(f"/patient/requests/{request_id}/responses")
        assert unauth_pat.status_code == 401

        pat_resp = await client.get(
            f"/patient/requests/{request_id}/responses",
            headers=patient_headers,
        )
        assert pat_resp.status_code == 200
        pat_data = pat_resp.json()
        assert len(pat_data["accepted_hospitals"]) == 1
        accepted_item = pat_data["accepted_hospitals"][0]
        assert accepted_item["hospital_id"] == str(acc_hosp.id)
        assert accepted_item["eta_minutes"] == 14
        assert accepted_item["note"] == "Ready at emergency pharmacy"
        assert 0.2 <= accepted_item["distance_km"] <= 0.7

        # 4. Choosing a non-accepting hospital is rejected
        bad_choose = await client.post(
            f"/patient/requests/{request_id}/choose",
            headers=patient_headers,
            json={"patient_id": str(patient.id), "hospital_id": str(dec_hosp.id)},
        )
        assert bad_choose.status_code == 400

        # 5. Patient chooses the accepting hospital -> creates DPDP consent
        choose_resp = await client.post(
            f"/patient/requests/{request_id}/choose",
            headers=patient_headers,
            json={"patient_id": str(patient.id), "hospital_id": str(acc_hosp.id)},
        )
        assert choose_resp.status_code == 200
        chosen = choose_resp.json()
        assert chosen["chosen_hospital_id"] == str(acc_hosp.id)
        consent_id = chosen["consent_id"]

        # Idempotent retry returns same consent
        retry_choose = await client.post(
            f"/patient/requests/{request_id}/choose",
            headers=patient_headers,
            json={"patient_id": str(patient.id), "hospital_id": str(acc_hosp.id)},
        )
        assert retry_choose.status_code == 200
        assert retry_choose.json()["consent_id"] == consent_id

        # 6. Patient views active consents
        consents_resp = await client.get(
            "/patient/consents",
            headers=patient_headers,
            params={"patient_id": str(patient.id)},
        )
        assert consents_resp.status_code == 200
        consents = consents_resp.json()
        assert len(consents) == 1
        assert consents[0]["status"] == ConsentStatus.GRANTED.value
        assert consents[0]["hospital_name"] == "Safdarjung Accept Hosp"

        # 7. Patient revokes consent
        revoke_resp = await client.delete(
            f"/patient/consents/{consent_id}",
            headers=patient_headers,
            params={"patient_id": str(patient.id)},
        )
        assert revoke_resp.status_code == 200
        assert revoke_resp.json()["status"] == ConsentStatus.REVOKED.value
        assert revoke_resp.json()["revoked_at"] is not None

        # Verify audit trail recorded choice, grant, and revocation
        audit_events = (
            await db_session.scalars(
                select(AuditEvent.event_type).where(
                    AuditEvent.event_type.in_(
                        ["patient_hospital_chosen", "consent_granted", "consent_revoked"]
                    )
                )
            )
        ).all()
        assert set(audit_events) == {
            "patient_hospital_chosen",
            "consent_granted",
            "consent_revoked",
        }


async def test_patient_reports_read_only_and_india_residency_constraint(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """GET /patient/reports returns FHIR metadata and DB enforces India S3 region."""
    hosp = Hospital(
        name="Reports Hospital",
        registration_no=f"REP-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.21 28.56)",
        address="Delhi",
        verified=True,
        contact="+91-11-12345678",
    )
    patient = Patient(
        name="Ananya Gupta",
        phone=f"+9198{uuid4().int % 100000000:08d}",
        abha_id=None,
        keycloak_sub=f"kc-rep-{uuid4().hex[:8]}",
    )
    db_session.add_all([hosp, patient])
    await db_session.flush()

    report = PatientReport(
        patient_id=patient.id,
        hospital_id=hosp.id,
        fhir_resource_type="DiagnosticReport",
        title="Complete Blood Count & Oncology Panel",
        summary="ANC 1,450/uL; Hemoglobin 10.8 g/dL; Cleared for cycle 3.",
        report_date=datetime.now(UTC) - timedelta(days=3),
        s3_bucket="medilink-reports-ap-south-1",
        s3_object_key=f"patients/{patient.id}/{uuid4()}.fhir.enc",
        s3_region="ap-south-1",
        sha256_hash="a" * 64,
    )
    db_session.add(report)
    await db_session.flush()

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    patient_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value],
        patient_id=patient.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        list_resp = await client.get(
            "/patient/reports",
            headers=patient_headers,
            params={"patient_id": str(patient.id)},
        )
        assert list_resp.status_code == 200
        reports = list_resp.json()
        assert len(reports) == 1
        assert reports[0]["s3_region"] == "ap-south-1"
        assert reports[0]["fhir_resource_type"] == "DiagnosticReport"

        detail_resp = await client.get(
            f"/patient/reports/{report.id}",
            headers=patient_headers,
            params={"patient_id": str(patient.id)},
        )
        assert detail_resp.status_code == 200
        assert detail_resp.json()["title"] == "Complete Blood Count & Oncology Panel"

    # DB CheckConstraint allows Neon Object Storage Singapore region (encrypted ciphertext only)
    neon_report = PatientReport(
        patient_id=patient.id,
        hospital_id=hosp.id,
        fhir_resource_type="DiagnosticReport",
        title="Neon Encrypted Panel",
        summary="Encrypted with AWS KMS ap-south-1 DEK",
        report_date=datetime.now(UTC),
        s3_bucket="medilink-reports-neon-ap-southeast-1",
        s3_object_key=f"patients/{patient.id}/{uuid4()}.enc",
        s3_region="ap-southeast-1",
        sha256_hash="c" * 64,
    )
    db_session.add(neon_report)
    await db_session.flush()

    # DB CheckConstraint rejects non-approved S3 regions such as us-east-1
    foreign_report = PatientReport(
        patient_id=patient.id,
        hospital_id=hosp.id,
        fhir_resource_type="DocumentReference",
        title="Illegal Foreign Storage",
        summary="Should fail",
        report_date=datetime.now(UTC),
        s3_bucket="us-bucket",
        s3_object_key=f"patients/{patient.id}/{uuid4()}.enc",
        s3_region="us-east-1",
        sha256_hash="b" * 64,
    )
    db_session.add(foreign_report)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
