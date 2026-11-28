"""Tests for 10-digit patient UID generation, hospital link popup workflow, and report access."""

import re
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import UserRole, get_jwt_verifier
from app.models.fhir_resource import FhirResource
from app.models.hospital import Hospital
from app.models.patient_report import PatientReport
from main import create_app


@pytest.mark.asyncio
async def test_patient_uid_generation_link_confirmation_and_reports(
    db_session: AsyncSession,
    test_settings: Settings,
    auth_authority,
) -> None:
    """End-to-end test: 10-digit UID -> link request -> reject/confirm -> view & add reports."""
    phone = f"+9199{uuid4().int % 100000000:08d}"

    hospital = Hospital(
        name="Apollo Metro Care",
        registration_no=f"LINK-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Sarita Vihar, New Delhi",
        verified=True,
        contact="+91-11-26925858",
    )
    other_hospital = Hospital(
        name="Max East Wing",
        registration_no=f"LINK-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2200 28.5800)",
        address="Patparganj, New Delhi",
        verified=True,
        contact="+91-11-43033333",
    )
    db_session.add_all([hospital, other_hospital])
    await db_session.flush()

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    hospital_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[
            SmartScope.HOSPITAL_REQUEST_READ.value,
            SmartScope.HOSPITAL_REQUEST_WRITE.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
            SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
        ],
        hospital_id=hospital.id,
    )
    other_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[
            SmartScope.HOSPITAL_REQUEST_READ.value,
            SmartScope.HOSPITAL_REQUEST_WRITE.value,
        ],
        hospital_id=other_hospital.id,
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Patient signs in with OTP -> gets a unique 10-digit UID + valid access_token
        login_res = await client.post(
            "/patient/auth/login",
            json={
                "phone": phone,
                "otp": "123456",
                "name": "Ananya Sharma",
            },
        )
        assert login_res.status_code == 200
        profile = login_res.json()
        patient_id = profile["id"]
        patient_uid = profile["uid"]
        assert re.fullmatch(r"\d{10}", patient_uid)
        assert profile["access_token"]
        patient_headers = {"Authorization": f"Bearer {profile['access_token']}"}

        # Repeat login preserves exact 10-digit UID
        repeat_res = await client.post(
            "/patient/auth/login",
            json={"phone": phone, "otp": "123456"},
        )
        assert repeat_res.status_code == 200
        assert repeat_res.json()["uid"] == patient_uid

        # 2. Unknown 10-digit UID returns 404
        missing_res = await client.post(
            "/api/v1/hospitals/patients/link-request",
            headers=hospital_headers,
            json={"patient_uid": "0000000000"},
        )
        assert missing_res.status_code == 404

        # 3. Hospital initiates link request with patient's 10-digit UID
        req_res = await client.post(
            "/api/v1/hospitals/patients/link-request",
            headers=hospital_headers,
            json={"patient_uid": patient_uid},
        )
        assert req_res.status_code == 201
        link_data = req_res.json()
        link_id = link_data["id"]
        assert link_data["status"] == "pending"
        assert link_data["patient_uid"] == patient_uid
        # PII withheld while pending
        assert link_data["patient_id"] is None
        assert link_data["patient_name"] is None

        # Before confirmation, hospital is blocked from viewing or adding reports
        blocked_get = await client.get(
            f"/api/v1/hospitals/patients/{patient_id}/reports",
            headers=hospital_headers,
        )
        assert blocked_get.status_code == 403
        blocked_post = await client.post(
            f"/api/v1/hospitals/patients/{patient_id}/reports",
            headers=hospital_headers,
            json={
                "fhir_resource_type": "DiagnosticReport",
                "title": "Blocked Report",
                "summary": "Should not succeed without consent",
            },
        )
        assert blocked_post.status_code == 403

        # 4. Other hospital rejects first, ensuring decline works cleanly
        rej_req = await client.post(
            "/api/v1/hospitals/patients/link-request",
            headers=other_headers,
            json={"patient_uid": patient_uid},
        )
        assert rej_req.status_code == 201
        rej_link_id = rej_req.json()["id"]

        pending_res = await client.get("/patient/links/pending", headers=patient_headers)
        assert pending_res.status_code == 200
        pending_items = pending_res.json()
        assert {item["id"] for item in pending_items} == {link_id, rej_link_id}

        decline_res = await client.post(
            f"/patient/links/{rej_link_id}/respond",
            headers=patient_headers,
            json={"action": "reject"},
        )
        assert decline_res.status_code == 200
        assert decline_res.json()["status"] == "rejected"

        # Rejected hospital still cannot read patient reports
        declined_get = await client.get(
            f"/api/v1/hospitals/patients/{patient_id}/reports",
            headers=other_headers,
        )
        assert declined_get.status_code == 403

        # 5. Patient confirms Apollo Metro Care link popup on mobile
        confirm_res = await client.post(
            f"/patient/links/{link_id}/respond",
            headers=patient_headers,
            json={"action": "confirm"},
        )
        assert confirm_res.status_code == 200
        confirmed = confirm_res.json()
        assert confirmed["status"] == "confirmed"
        assert confirmed["consent_id"] is not None

        # Pending queue no longer shows handled links
        remaining = await client.get("/patient/links/pending", headers=patient_headers)
        assert remaining.status_code == 200
        assert remaining.json() == []

        # 6. Hospital polls link status -> now receives patient_id & patient_name
        poll_res = await client.get(
            f"/api/v1/hospitals/patients/links/{link_id}",
            headers=hospital_headers,
        )
        assert poll_res.status_code == 200
        poll_data = poll_res.json()
        assert poll_data["status"] == "confirmed"
        assert poll_data["patient_id"] == patient_id
        assert poll_data["patient_name"] == "Ananya Sharma"

        # Seed a prior report from another source to ensure linked hospital can view history
        prior_report = PatientReport(
            patient_id=patient_id,
            hospital_id=other_hospital.id,
            fhir_resource_type="Observation",
            title="Baseline Lipid Panel",
            summary="Total cholesterol 178 mg/dL, LDL 96 mg/dL.",
            report_date=datetime.now(UTC),
            s3_bucket="medilink-reports-ap-south-1",
            s3_object_key=f"patients/{patient_id}/prior-lipid.json",
            s3_region="ap-south-1",
            sha256_hash="a" * 64,
        )
        db_session.add(prior_report)
        await db_session.flush()

        # 7. Linked hospital lists existing patient reports
        list_res = await client.get(
            f"/api/v1/hospitals/patients/{patient_id}/reports",
            headers=hospital_headers,
        )
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1
        assert list_res.json()[0]["title"] == "Baseline Lipid Panel"

        # 8. Linked hospital adds a new medical report -> persisted + FHIR DocumentReference
        add_res = await client.post(
            f"/api/v1/hospitals/patients/{patient_id}/reports",
            headers=hospital_headers,
            json={
                "fhir_resource_type": "DiagnosticReport",
                "title": "12-Lead ECG & Troponin-I",
                "summary": "Normal sinus rhythm 74 bpm; Troponin-I < 0.01 ng/mL.",
            },
        )
        assert add_res.status_code == 201
        created_report = add_res.json()
        assert created_report["title"] == "12-Lead ECG & Troponin-I"
        assert created_report["hospital_name"] == "Apollo Metro Care"

        fhir_row = (
            await db_session.scalars(
                select(FhirResource).where(FhirResource.report_id == created_report["id"])
            )
        ).one_or_none()
        assert fhir_row is not None
        assert fhir_row.resource_type == "DocumentReference"

        # Patient can also view the newly added report in the mobile reports endpoint
        patient_reports_res = await client.get(
            f"/patient/reports?patient_id={patient_id}",
            headers=patient_headers,
        )
        assert patient_reports_res.status_code == 200
        titles = [item["title"] for item in patient_reports_res.json()]
        assert "12-Lead ECG & Troponin-I" in titles
        assert "Baseline Lipid Panel" in titles

        # 9. Hospital DPDP consents endpoint lists the active consent grant without 403
        hosp_consents_res = await client.get(
            f"/api/v1/hospitals/consents?patient_uid={patient_uid}",
            headers=hospital_headers,
        )
        assert hosp_consents_res.status_code == 200
        hosp_consents = hosp_consents_res.json()
        assert len(hosp_consents) == 1
        assert hosp_consents[0]["patient_name"] == "Ananya Sharma"
        assert hosp_consents[0]["status"] == "granted"

        other_consents_res = await client.get(
            "/api/v1/hospitals/consents",
            headers=other_headers,
        )
        assert other_consents_res.status_code == 200
        assert other_consents_res.json() == []

        # 10. Disallowed file type (.txt) is rejected with HTTP 400
        bad_upload = await client.post(
            f"/api/v1/hospitals/patients/{patient_id}/reports/upload",
            headers=hospital_headers,
            data={
                "fhir_resource_type": "DocumentReference",
                "title": "Plain Text",
                "summary": "Should be rejected",
            },
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        assert bad_upload.status_code == 400

        # 11. Linked hospital attaches a PDF via multipart upload (drag-and-drop backend)
        sample_pdf = b"%PDF-1.4\n1 0 obj\n<< /Title (Echo Lab Report) >>\nendobj\n"
        upload_res = await client.post(
            f"/api/v1/hospitals/patients/{patient_id}/reports/upload",
            headers=hospital_headers,
            data={
                "fhir_resource_type": "DocumentReference",
                "title": "2D Echo Lab Attachment",
                "summary": "LVEF 60%, normal valve morphology.",
            },
            files={"file": ("echo_lab_report.pdf", sample_pdf, "application/pdf")},
        )
        assert upload_res.status_code == 201
        uploaded = upload_res.json()
        assert uploaded["original_filename"] == "echo_lab_report.pdf"
        assert uploaded["content_type"] == "application/pdf"
        assert uploaded["file_size_bytes"] == len(sample_pdf)

        file_res = await client.get(
            f"/api/v1/hospitals/patients/{patient_id}/reports/{uploaded['id']}/file",
            headers=hospital_headers,
        )
        assert file_res.status_code == 200
        assert file_res.content == sample_pdf

        patient_file_res = await client.get(
            f"/patient/reports/{uploaded['id']}/file?patient_id={patient_id}",
            headers=patient_headers,
        )
        assert patient_file_res.status_code == 200
        assert patient_file_res.content == sample_pdf

        blocked_file = await client.get(
            f"/api/v1/hospitals/patients/{patient_id}/reports/{uploaded['id']}/file",
            headers=other_headers,
        )
        assert blocked_file.status_code == 403
