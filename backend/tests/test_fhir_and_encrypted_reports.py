"""Phase 6 tests: FHIR R4 endpoints, AES-256-GCM+KMS S3 encryption, consent, tamper check."""

import hashlib
import io
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from botocore.stub import ANY, Stubber
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import UserRole, get_jwt_verifier
from app.models import AuditEvent, ConsentStatus, Hospital, Patient, PatientConsent, PatientReport
from app.services.crypto_storage import (
    Boto3KmsS3Backend,
    EncryptedReportStorageService,
    InMemoryKmsS3Backend,
    get_report_storage_service,
)
from main import create_app


async def _clean_clinical_tables(db_session: AsyncSession) -> None:
    """Reset clinical, consent, FHIR, and audit tables between integration tests."""
    for table in (
        "fhir_resources",
        "patient_request_choices",
        "patient_consents",
        "patient_reports",
        "request_notifications",
        "request_responses",
        "requests",
        "hospital_users",
        "external_oauth_clients",
        "audit_events",
        "patients",
        "hospitals",
    ):
        await db_session.execute(text(f"DELETE FROM {table}"))


async def test_fhir_r4_create_read_search_and_validation(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Exercise Patient, Observation, DiagnosticReport, and DocumentReference FHIR R4 flows."""
    await _clean_clinical_tables(db_session)

    hosp = Hospital(
        name="AIIMS FHIR Node",
        registration_no=f"FHIR-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Ansari Nagar, Delhi",
        verified=True,
        contact="+91-11-26588500",
    )
    db_session.add(hosp)
    await db_session.flush()

    storage = EncryptedReportStorageService(InMemoryKmsS3Backend(), test_settings)

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier
    app.dependency_overrides[get_report_storage_service] = lambda: storage

    hosp_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.SYSTEM_ALL_READ.value, SmartScope.SYSTEM_ALL_WRITE.value],
        hospital_id=hosp.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Invalid FHIR R4 Observation missing required 'status' & 'code' returns 422
        bad_obs = await client.post(
            "/api/v1/fhir/Observation",
            headers=hosp_headers,
            json={"resourceType": "Observation", "subject": {"reference": f"Patient/{uuid4()}"}},
        )
        assert bad_obs.status_code == 422

        # 2. Create FHIR R4 Patient
        patient_resp = await client.post(
            "/api/v1/fhir/Patient",
            headers=hosp_headers,
            json={
                "resourceType": "Patient",
                "name": [{"use": "official", "family": "Kapoor", "given": ["Aarav"]}],
                "gender": "male",
                "birthDate": "1989-04-12",
                "telecom": [{"system": "phone", "value": "+919811112222"}],
            },
        )
        assert patient_resp.status_code == 201
        assert "application/fhir+json" in patient_resp.headers["content-type"]
        patient_fhir = patient_resp.json()
        patient_id = UUID(patient_fhir["id"])

        # 3. Patient grants DPDP consent to AIIMS FHIR Node
        pat_headers = auth_authority.make_headers(
            realm="patients",
            roles=[UserRole.PATIENT],
            scopes=[
                SmartScope.PATIENT_CONSENT_READ.value,
                SmartScope.PATIENT_CONSENT_WRITE.value,
                SmartScope.PATIENT_OBSERVATION_READ.value,
            ],
            patient_id=patient_id,
        )
        grant_resp = await client.post(
            "/api/v1/patient/consents",
            headers=pat_headers,
            json={
                "patient_id": str(patient_id),
                "hospital_id": str(hosp.id),
                "purpose": "oncology_chemotherapy_clearance",
                "expires_in_hours": 48,
            },
        )
        assert grant_resp.status_code == 201

        # 4. Create Observation, DiagnosticReport, and DocumentReference
        obs_resp = await client.post(
            "/api/v1/fhir/Observation",
            headers=hosp_headers,
            json={
                "resourceType": "Observation",
                "status": "final",
                "category": [{"coding": [{"code": "laboratory"}]}],
                "code": {"coding": [{"system": "http://loinc.org", "code": "718-7"}]},
                "subject": {"reference": f"Patient/{patient_id}"},
                "effectiveDateTime": "2026-11-28T08:00:00Z",
                "valueQuantity": {"value": 11.4, "unit": "g/dL"},
            },
        )
        assert obs_resp.status_code == 201
        obs_id = obs_resp.json()["id"]

        diag_resp = await client.post(
            "/api/v1/fhir/DiagnosticReport",
            headers=hosp_headers,
            json={
                "resourceType": "DiagnosticReport",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "58410-2"}]},
                "subject": {"reference": f"Patient/{patient_id}"},
                "issued": "2026-11-28T08:30:00Z",
                "result": [{"reference": f"Observation/{obs_id}"}],
                "conclusion": "Cleared for Cisplatin cycle 3.",
            },
        )
        assert diag_resp.status_code == 201
        diag_id = diag_resp.json()["id"]

        doc_resp = await client.post(
            "/api/v1/fhir/DocumentReference",
            headers=hosp_headers,
            json={
                "resourceType": "DocumentReference",
                "status": "current",
                "type": {"coding": [{"system": "http://loinc.org", "code": "11502-2"}]},
                "subject": {"reference": f"Patient/{patient_id}"},
                "content": [
                    {"attachment": {"contentType": "application/pdf", "title": "CBC.pdf"}}
                ],
            },
        )
        assert doc_resp.status_code == 201
        doc_id = doc_resp.json()["id"]

        # 5. Direct reads succeed & write access-log audit rows
        for rtype, rid in (
            ("Patient", str(patient_id)),
            ("Observation", obs_id),
            ("DiagnosticReport", diag_id),
            ("DocumentReference", doc_id),
        ):
            r = await client.get(f"/api/v1/fhir/{rtype}/{rid}", headers=hosp_headers)
            assert r.status_code == 200
            assert r.json()["resourceType"] == rtype

        # 6. Search by patient & LOINC code returns valid FHIR Bundle searchset
        search_resp = await client.get(
            "/api/v1/fhir/Observation",
            headers=hosp_headers,
            params={"patient": f"Patient/{patient_id}", "code": "718-7", "status": "final"},
        )
        assert search_resp.status_code == 200
        bundle = search_resp.json()
        assert bundle["resourceType"] == "Bundle"
        assert bundle["type"] == "searchset"
        assert bundle["total"] == 1
        assert bundle["entry"][0]["resource"]["id"] == obs_id

        # 7. Access logs written with zero PHI in audit payload
        access_audits = (
            await db_session.scalars(
                select(AuditEvent).where(AuditEvent.entity_type == "fhir_access")
            )
        ).all()
        assert len(access_audits) >= 5
        for ev in access_audits:
            assert "Aarav" not in str(ev.payload_json)
            assert "Kapoor" not in str(ev.payload_json)


async def test_consent_enforcement_allowed_expired_revoked(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Verify hospital read/download works only with active consent and blocks expired/revoked."""
    await _clean_clinical_tables(db_session)

    hosp_allowed = Hospital(
        name="Max Saket",
        registration_no=f"CON-A-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2119 28.5276)",
        address="Saket, Delhi",
        verified=True,
        contact="+91-11-26515050",
    )
    hosp_unconsented = Hospital(
        name="Unconsented Clinic",
        registration_no=f"CON-B-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2058 28.5681)",
        address="Delhi",
        verified=True,
        contact="+91-11-26707444",
    )
    patient = Patient(
        name="Priya Nair",
        phone="+919822223333",
        keycloak_sub=f"kc-priya-{uuid4().hex[:6]}",
    )
    db_session.add_all([hosp_allowed, hosp_unconsented, patient])
    await db_session.flush()

    storage = EncryptedReportStorageService(InMemoryKmsS3Backend(), test_settings)

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier
    app.dependency_overrides[get_report_storage_service] = lambda: storage

    pat_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[
            SmartScope.PATIENT_CONSENT_READ.value,
            SmartScope.PATIENT_CONSENT_WRITE.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
        ],
        patient_id=patient.id,
    )
    hosp_a_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[
            SmartScope.SYSTEM_ALL_READ.value,
            SmartScope.SYSTEM_ALL_WRITE.value,
        ],
        hospital_id=hosp_allowed.id,
    )
    hosp_b_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.SYSTEM_ALL_READ.value],
        hospital_id=hosp_unconsented.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Upload encrypted report as patient directly
        up_resp = await client.post(
            "/api/v1/reports/upload",
            headers=pat_headers,
            data={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp_allowed.id),
                "title": "PET-CT Scan Report",
                "summary": "Baseline PET-CT encrypted PDF",
            },
            files={"file": ("pet_ct.pdf", b"%PDF-1.7\nConfidential Scan", "application/pdf")},
        )
        assert up_resp.status_code == 201
        report_id = up_resp.json()["id"]

        # 2. Without consent -> BOTH hospitals get 403 Forbidden
        assert (
            await client.get(f"/api/v1/reports/{report_id}/download", headers=hosp_a_headers)
        ).status_code == 403
        assert (
            await client.get(
                "/api/v1/patient/reports",
                headers=hosp_b_headers,
                params={"patient_id": str(patient.id)},
            )
        ).status_code == 403

        # 3. Patient grants an already-expired consent directly in DB -> 403 "expired"
        expired_consent = PatientConsent(
            patient_id=patient.id,
            hospital_id=hosp_allowed.id,
            purpose="follow_up",
            scope="fhir:DiagnosticReport,DocumentReference",
            status=ConsentStatus.GRANTED,
            granted_at=datetime.now(UTC) - timedelta(days=5),
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        db_session.add(expired_consent)
        await db_session.flush()

        exp_resp = await client.get(
            f"/api/v1/reports/{report_id}/download",
            headers=hosp_a_headers,
        )
        assert exp_resp.status_code == 403
        assert "expired" in exp_resp.json()["detail"].lower()

        # 4. Patient grants active consent to hosp_allowed -> read & download succeed
        grant_resp = await client.post(
            "/api/v1/patient/consents",
            headers=pat_headers,
            json={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp_allowed.id),
                "purpose": "tumor_board_review",
                "expires_in_hours": 12,
            },
        )
        assert grant_resp.status_code == 201
        consent_id = grant_resp.json()["id"]

        ok_dl = await client.get(
            f"/api/v1/reports/{report_id}/download",
            headers=hosp_a_headers,
        )
        assert ok_dl.status_code == 200
        assert ok_dl.content == b"%PDF-1.7\nConfidential Scan"

        # Unconsented hospital STILL blocked (403) and unscoped search returns 0 entries
        assert (
            await client.get(f"/api/v1/reports/{report_id}/download", headers=hosp_b_headers)
        ).status_code == 403
        unconsented_search = await client.get(
            "/api/v1/fhir/DocumentReference",
            headers=hosp_b_headers,
        )
        assert unconsented_search.status_code == 200
        assert unconsented_search.json()["total"] == 0

        # 5. Patient revokes consent -> takes effect immediately
        revoke_resp = await client.delete(
            f"/api/v1/patient/consents/{consent_id}",
            headers=pat_headers,
            params={"patient_id": str(patient.id)},
        )
        assert revoke_resp.status_code == 200

        after_revoke = await client.get(
            f"/api/v1/reports/{report_id}/download",
            headers=hosp_a_headers,
        )
        assert after_revoke.status_code == 403
        assert "revoked" in after_revoke.json()["detail"].lower()


async def test_encryption_roundtrip_and_tamper_detection(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Verify AES-256-GCM+KMS S3 encryption round-trip, SHA-256 check, and tamper detection."""
    await _clean_clinical_tables(db_session)

    hosp = Hospital(
        name="Apollo Crypto Diagnostics",
        registration_no=f"ENC-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2833 28.5407)",
        address="Sarita Vihar, Delhi",
        verified=True,
        contact="+91-11-71791090",
    )
    patient = Patient(
        name="Kabir Sharma",
        phone="+919833334444",
        keycloak_sub=f"kc-kabir-{uuid4().hex[:6]}",
    )
    db_session.add_all([hosp, patient])
    await db_session.flush()

    backend = InMemoryKmsS3Backend()
    storage = EncryptedReportStorageService(backend, test_settings)

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier
    app.dependency_overrides[get_report_storage_service] = lambda: storage

    pat_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[
            SmartScope.PATIENT_CONSENT_WRITE.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
        ],
        patient_id=patient.id,
    )
    hosp_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[
            SmartScope.SYSTEM_ALL_READ.value,
            SmartScope.SYSTEM_ALL_WRITE.value,
        ],
        hospital_id=hosp.id,
    )

    sample_pdf = b"%PDF-1.4 Biopsy Histopathology Result: HER2+ Grade 2 Sensitivity Data"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Grant consent
        await client.post(
            "/api/v1/patient/consents",
            headers=pat_headers,
            json={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "purpose": "histopathology_upload_and_review",
                "expires_in_hours": 24,
            },
        )

        # Upload file -> encrypted with AES-256-GCM + wrapped DEK before S3 upload
        upload_resp = await client.post(
            "/api/v1/reports/upload",
            headers=hosp_headers,
            data={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "title": "Histopathology Biopsy PDF",
                "summary": "Encrypted S3 object test",
            },
            files={"file": ("biopsy.pdf", sample_pdf, "application/pdf")},
        )
        assert upload_resp.status_code == 201
        meta = upload_resp.json()
        report_id = UUID(meta["id"])
        assert meta["s3_region"] == "ap-south-1"
        assert meta["encryption_alg"] == "AES-256-GCM"
        assert meta["fhir_document_reference_id"] is not None

        # Raw S3 object is encrypted ciphertext matching stored SHA-256
        s3_tuple = (meta["s3_bucket"], meta["s3_object_key"])
        stored_s3_bytes = backend.objects[s3_tuple]
        assert stored_s3_bytes != sample_pdf
        assert b"Biopsy" not in stored_s3_bytes
        assert meta["sha256_hash"] == hashlib.sha256(stored_s3_bytes).hexdigest()

        # Verify DB columns saved KMS-wrapped key material
        db_report = await db_session.get(PatientReport, report_id)
        assert db_report is not None
        assert db_report.encrypted_dek_b64 is not None
        assert db_report.nonce_b64 is not None

        # Integrity verify succeeds (and catches mismatched on-chain hash simulation)
        verify_ok = await client.get(
            f"/api/v1/reports/{report_id}/verify",
            headers=hosp_headers,
            params={"on_chain_sha256": meta["sha256_hash"]},
        )
        assert verify_ok.status_code == 200
        v_body = verify_ok.json()
        assert v_body["integrity_verified"] is True
        assert v_body["gcm_tag_valid"] is True
        assert v_body["recomputed_sha256"] == meta["sha256_hash"]

        verify_chain_mismatch = await client.get(
            f"/api/v1/reports/{report_id}/verify",
            headers=hosp_headers,
            params={"on_chain_sha256": "0" * 64},
        )
        assert verify_chain_mismatch.status_code == 200
        assert verify_chain_mismatch.json()["integrity_verified"] is False

        # Round-trip download returns exact original bytes
        dl_resp = await client.get(
            f"/api/v1/reports/{report_id}/download",
            headers=hosp_headers,
        )
        assert dl_resp.status_code == 200
        assert dl_resp.content == sample_pdf

        # Simulate malicious S3 object tampering (flip 1 bit in ciphertext)
        tampered = bytearray(stored_s3_bytes)
        tampered[-1] ^= 0x01
        backend.objects[s3_tuple] = bytes(tampered)

        tamper_verify = await client.get(
            f"/api/v1/reports/{report_id}/verify",
            headers=hosp_headers,
        )
        assert tamper_verify.status_code == 200
        tamper_body = tamper_verify.json()
        assert tamper_body["integrity_verified"] is False
        assert tamper_body["gcm_tag_valid"] is False
        assert tamper_body["recomputed_sha256"] != tamper_body["stored_sha256"]

        # Tampered object refuses decryption/download with 409 Conflict
        tamper_dl = await client.get(
            f"/api/v1/reports/{report_id}/download",
            headers=hosp_headers,
        )
        assert tamper_dl.status_code == 409

        tamper_audits = (
            await db_session.scalars(
                select(AuditEvent).where(AuditEvent.event_type == "report_tamper_detected")
            )
        ).all()
        assert len(tamper_audits) >= 2


def test_boto3_kms_s3_backend_localstack_protocol(test_settings) -> None:
    """Verify Boto3KmsS3Backend issues ap-south-1 LocalStack GenerateDataKey/Put/Get/Decrypt."""
    localstack_settings = test_settings.model_copy(
        update={
            "AWS_ENDPOINT_URL": "http://localhost:4566",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
        }
    )
    backend = Boto3KmsS3Backend(localstack_settings)
    storage = EncryptedReportStorageService(backend, localstack_settings)

    dek = os.urandom(32)
    wrapped_dek = b"kms-wrapped-dek-blob"
    report_id = uuid4()
    patient_id = uuid4()
    plaintext = b"DICOM-HEADER-ENCRYPTED-STREAM"

    kms_stub = Stubber(backend._kms)
    s3_stub = Stubber(backend._s3)

    captured_s3_body: dict[str, bytes] = {}

    kms_stub.add_response(
        "generate_data_key",
        {
            "CiphertextBlob": wrapped_dek,
            "Plaintext": dek,
            "KeyId": "arn:aws:kms:ap-south-1:000000000000:key/test-key",
        },
        {"KeyId": ANY, "KeySpec": "AES_256", "EncryptionContext": ANY},
    )
    s3_stub.add_response(
        "put_object",
        {"ETag": '"stubbed"'},
        {
            "Bucket": "medilink-reports-ap-south-1",
            "Key": ANY,
            "Body": ANY,
            "ContentType": "application/octet-stream",
            "Metadata": ANY,
        },
    )

    orig_put = backend._s3.put_object

    def _capturing_put(*args, **kwargs):
        captured_s3_body["blob"] = kwargs["Body"]
        return orig_put(*args, **kwargs)

    backend._s3.put_object = _capturing_put

    with kms_stub, s3_stub:
        upload = storage.encrypt_and_upload(
            report_id=report_id,
            patient_id=patient_id,
            plaintext_bytes=plaintext,
            content_type="application/dicom",
            filename="scan.dcm",
        )

        # Now stub get_object + kms.decrypt for round-trip decryption
        s3_stub.add_response(
            "get_object",
            {"Body": io.BytesIO(captured_s3_body["blob"])},
            {"Bucket": upload.s3_bucket, "Key": upload.s3_object_key},
        )
        kms_stub.add_response(
            "decrypt",
            {"Plaintext": dek, "KeyId": upload.kms_key_id},
            {"CiphertextBlob": wrapped_dek, "EncryptionContext": ANY},
        )

        decrypted = storage.fetch_and_decrypt(
            report_id=report_id,
            patient_id=patient_id,
            s3_bucket=upload.s3_bucket,
            s3_object_key=upload.s3_object_key,
            s3_region=upload.s3_region,
            encrypted_dek_b64=upload.encrypted_dek_b64,
            content_type="application/dicom",
            expected_sha256=upload.sha256_hash,
        )

    assert decrypted == plaintext


def test_boto3_hybrid_aws_kms_ap_south_1_and_neon_object_storage_roundtrip(test_settings) -> None:
    """Verify hybrid AWS KMS (ap-south-1) + Neon Object Storage (ap-southeast-1) roundtrip."""
    neon_settings = test_settings.model_copy(
        update={
            "DATA_RESIDENCY_REGION": "ap-south-1",
            "AWS_REGION": "ap-south-1",
            "AWS_ENDPOINT_URL": None,
            "AWS_ACCESS_KEY_ID": "aws_kms_key",
            "AWS_SECRET_ACCESS_KEY": "aws_kms_secret",
            "STORAGE_PROVIDER": "neon",
            "NEON_PLAN": "scale",
            "ALLOW_NEON_SINGAPORE_RESIDENCY": True,
            "AWS_ENDPOINT_URL_S3": "https://br-prod-main.storage.c-1.ap-southeast-1.aws.neon.tech",
            "NEON_OBJECT_STORAGE_BUCKET": "medilink-reports-neon-ap-southeast-1",
            "NEON_OBJECT_STORAGE_REGION": "ap-southeast-1",
            "NEON_ACCESS_KEY_ID": "nak_live_test",
            "NEON_SECRET_ACCESS_KEY": "nsk_live_test",
        }
    )
    backend = Boto3KmsS3Backend(neon_settings)
    assert backend._kms.meta.region_name == "ap-south-1"
    assert backend._s3.meta.region_name == "ap-southeast-1"
    assert (
        backend._s3.meta.endpoint_url
        == "https://br-prod-main.storage.c-1.ap-southeast-1.aws.neon.tech"
    )

    storage = EncryptedReportStorageService(backend, neon_settings)
    dek = os.urandom(32)
    wrapped_dek = b"aws-mumbai-kms-wrapped-dek"
    report_id = uuid4()
    patient_id = uuid4()
    plaintext = b"%PDF-1.7 Encrypted Biopsy Report Payload"

    kms_stub = Stubber(backend._kms)
    s3_stub = Stubber(backend._s3)
    captured_blob: dict[str, bytes] = {}

    kms_stub.add_response(
        "generate_data_key",
        {
            "CiphertextBlob": wrapped_dek,
            "Plaintext": dek,
            "KeyId": "arn:aws:kms:ap-south-1:111122223333:key/mumbai-cmk",
        },
        {
            "KeyId": ANY,
            "KeySpec": "AES_256",
            "EncryptionContext": {
                "app": "medilink",
                "patient_id": str(patient_id),
                "report_id": str(report_id),
                "residency": "ap-south-1",
            },
        },
    )
    s3_stub.add_response(
        "put_object",
        {"ETag": '"neon-etag-1"'},
        {
            "Bucket": "medilink-reports-neon-ap-southeast-1",
            "Key": ANY,
            "Body": ANY,
            "ContentType": "application/octet-stream",
            "Metadata": ANY,
        },
    )

    orig_put = backend._s3.put_object

    def _capture_put(*args, **kwargs):
        captured_blob["body"] = kwargs["Body"]
        return orig_put(*args, **kwargs)

    backend._s3.put_object = _capture_put

    with kms_stub, s3_stub:
        upload = storage.encrypt_and_upload(
            report_id=report_id,
            patient_id=patient_id,
            plaintext_bytes=plaintext,
            content_type="application/pdf",
            filename="biopsy.pdf",
        )
        assert upload.s3_bucket == "medilink-reports-neon-ap-southeast-1"
        assert upload.s3_region == "ap-southeast-1"

        s3_stub.add_response(
            "get_object",
            {"Body": io.BytesIO(captured_blob["body"])},
            {"Bucket": upload.s3_bucket, "Key": upload.s3_object_key},
        )
        kms_stub.add_response(
            "decrypt",
            {"Plaintext": dek, "KeyId": upload.kms_key_id},
            {
                "CiphertextBlob": wrapped_dek,
                "EncryptionContext": {
                    "app": "medilink",
                    "patient_id": str(patient_id),
                    "report_id": str(report_id),
                    "residency": "ap-south-1",
                },
            },
        )
        decrypted = storage.fetch_and_decrypt(
            report_id=report_id,
            patient_id=patient_id,
            s3_bucket=upload.s3_bucket,
            s3_object_key=upload.s3_object_key,
            s3_region=upload.s3_region,
            encrypted_dek_b64=upload.encrypted_dek_b64,
            content_type="application/pdf",
            expected_sha256=upload.sha256_hash,
        )

    assert decrypted == plaintext
    assert hashlib.sha256(captured_blob["body"]).hexdigest() == upload.sha256_hash
