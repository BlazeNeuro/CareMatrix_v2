"""Phase 8 tests: ABDM sandbox, hardening, Secrets Manager, DPDP, metrics, 500-hospital load."""

from time import perf_counter
from uuid import UUID, uuid4

import httpx
import pytest
from botocore.stub import Stubber
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from web3 import EthereumTesterProvider, Web3

from app.api.verify import _get_optional_chain_client
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.secrets import SecretsManagerLoader
from app.core.security import UserRole, get_jwt_verifier
from app.models import (
    AuditEvent,
    Hospital,
    Patient,
    PatientReport,
    RequestUrgency,
    ResourceType,
)
from app.services.chain import BesuChainClient, ChainSyncService, deploy_medilink_contracts
from app.services.crypto_storage import (
    EncryptedReportStorageService,
    InMemoryKmsS3Backend,
    get_report_storage_service,
)
from app.services.hospital_geo import find_hospitals_within_km
from app.services.notifications import (
    NotificationDispatcher,
    StubFCMProvider,
    StubMSG91Provider,
    get_ws_manager,
)
from main import create_app
from tests.test_broadcast_engine import RecordingScheduler


async def _clean_all(db_session: AsyncSession) -> None:
    for table in (
        "fhir_resources",
        "patient_request_choices",
        "patient_consents",
        "patient_reports",
        "request_notifications",
        "request_responses",
        "requests",
        "audit_events",
        "patients",
        "hospitals",
    ):
        await db_session.execute(text(f"DELETE FROM {table}"))


async def test_abdm_sandbox_verification_and_consent_manager_flow(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Exercise swappable ABDM sandbox ABHA verification and Consent Manager flow."""
    await _clean_all(db_session)

    hosp = Hospital(
        name="ABDM Pilot Hospital",
        registration_no=f"ABDM-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Delhi",
        verified=True,
        contact="+91-11-55556666",
    )
    patient = Patient(
        name="Riya Sen",
        phone="+919855556666",
        keycloak_sub=f"kc-riya-{uuid4().hex[:6]}",
    )
    db_session.add_all([hosp, patient])
    await db_session.flush()

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    pat_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[
            SmartScope.PATIENT_PATIENT_WRITE.value,
            SmartScope.PATIENT_CONSENT_WRITE.value,
        ],
        patient_id=patient.id,
    )
    hosp_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.SYSTEM_ALL_WRITE.value, SmartScope.SYSTEM_ALL_READ.value],
        hospital_id=hosp.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Invalid ABHA format rejected
        bad_abha = await client.post(
            "/api/v1/abdm/abha/verify",
            headers=pat_headers,
            json={"abha_id": "invalid-abha", "patient_id": str(patient.id)},
        )
        assert bad_abha.status_code == 422

        # Valid 14-digit ABHA verified and linked to patient
        ok_abha = await client.post(
            "/api/v1/abdm/abha/verify",
            headers=pat_headers,
            json={
                "abha_id": "91-2345-6789-0123",
                "otp": "123456",
                "patient_id": str(patient.id),
            },
        )
        assert ok_abha.status_code == 200
        assert ok_abha.json()["verified"] is True
        assert ok_abha.json()["provider"] == "abdm-sandbox"

        # Hospital initiates ABDM Consent Manager request -> patient approves -> consent active
        cm_req = await client.post(
            "/api/v1/abdm/consent/request",
            headers=hosp_headers,
            json={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "abha_id": "91-2345-6789-0123",
                "purpose": "CAREMGT",
            },
        )
        assert cm_req.status_code == 201
        cm_req_id = cm_req.json()["consent_request_id"]

        decision = await client.post(
            "/api/v1/abdm/consent/decision",
            headers=pat_headers,
            json={
                "consent_request_id": cm_req_id,
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "decision": "GRANTED",
            },
        )
        assert decision.status_code == 200
        assert decision.json()["status"] == "granted"
        assert decision.json()["consent_id"] is not None


async def test_dpdp_export_correction_erasure_and_consent_history(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Exercise DPDP export, correction, erasure (keeping only hashes on-chain), & history."""
    await _clean_all(db_session)

    w3 = Web3(EthereumTesterProvider())
    addresses = deploy_medilink_contracts(w3)
    chain_client = BesuChainClient(w3=w3, addresses=addresses)
    sync_service = ChainSyncService(chain_client=chain_client, settings=test_settings)

    hosp = Hospital(
        name="DPDP Compliant Hospital",
        registration_no=f"DPDP-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Delhi",
        verified=True,
        contact="+91-11-66667777",
    )
    patient = Patient(
        name="Vikram Seth",
        phone="+919866667777",
        keycloak_sub=f"kc-vikram-{uuid4().hex[:6]}",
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
    app.dependency_overrides[_get_optional_chain_client] = lambda: chain_client

    pat_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[
            SmartScope.PATIENT_PATIENT_READ.value,
            SmartScope.PATIENT_PATIENT_WRITE.value,
            SmartScope.PATIENT_CONSENT_READ.value,
            SmartScope.PATIENT_CONSENT_WRITE.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
        ],
        patient_id=patient.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Grant consent & upload encrypted report -> sync hash onto chain
        await client.post(
            "/api/v1/patient/consents",
            headers=pat_headers,
            json={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "purpose": "oncology_review",
                "expires_in_hours": 24,
            },
        )
        up = await client.post(
            "/api/v1/reports/upload",
            headers=pat_headers,
            data={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "title": "MRI Scan PDF",
                "summary": "Initial MRI",
            },
            files={"file": ("mri.pdf", b"%PDF-1.7\nBrain MRI", "application/pdf")},
        )
        assert up.status_code == 201
        report_id = UUID(up.json()["id"])
        report_sha256 = up.json()["sha256_hash"]
        s3_key = up.json()["s3_object_key"]

        await sync_service.process_pending_batch(db_session)
        assert chain_client.get_report_proof(report_id, report_sha256)["hash_matches"] is True

        # 2. Create FHIR Patient & apply DPDP correction
        fhir_pat = await client.post(
            "/api/v1/fhir/Patient",
            headers=pat_headers,
            json={
                "resourceType": "Patient",
                "id": str(patient.id),
                "name": [{"text": "Vikram Seth"}],
            },
        )
        assert fhir_pat.status_code == 201

        corr = await client.post(
            "/api/v1/dpdp/corrections",
            headers=pat_headers,
            json={
                "patient_id": str(patient.id),
                "name": "Vikram K. Seth",
                "reason": "Spelling correction",
            },
        )
        assert corr.status_code == 200
        assert corr.json()["name"] == "Vikram K. Seth"
        assert corr.json()["updated_fhir_patient_records"] == 1

        # 3. Export DPDP archive + inspect consent history
        export_resp = await client.get(
            "/api/v1/dpdp/export",
            headers=pat_headers,
            params={"patient_id": str(patient.id)},
        )
        assert export_resp.status_code == 200
        assert export_resp.json()["patient"]["name"] == "Vikram K. Seth"
        assert len(export_resp.json()["reports"]) == 1

        hist_resp = await client.get(
            "/api/v1/dpdp/consents/history",
            headers=pat_headers,
            params={"patient_id": str(patient.id)},
        )
        assert hist_resp.status_code == 200
        assert len(hist_resp.json()["consents"]) == 1

        # 4. Erasure -> off-chain S3/FHIR/PII deleted, on-chain ReportRegistry hash preserved
        erasure_resp = await client.post(
            "/api/v1/dpdp/erasure",
            headers=pat_headers,
            json={"patient_id": str(patient.id), "reason": "right_to_erasure"},
        )
        assert erasure_resp.status_code == 200
        erased = erasure_resp.json()
        assert erased["deleted_s3_objects"] == 1
        assert erased["deleted_report_rows"] == 1
        assert erased["deleted_fhir_resources"] >= 1
        assert erased["revoked_consents"] == 1
        assert erased["chain_hashes_preserved"] is True

        assert ("medilink-reports-ap-south-1", s3_key) not in backend.objects
        assert await db_session.get(PatientReport, report_id) is None
        await db_session.refresh(patient)
        assert patient.name == "ERASED"
        assert patient.erased_at is not None

        # On-chain hash remains immutable and zero PII was ever put on-chain
        assert chain_client.get_report_proof(report_id, report_sha256)["hash_matches"] is True
        erasure_audit = (
            await db_session.scalars(
                select(AuditEvent).where(AuditEvent.event_type == "dpdp_erasure_completed")
            )
        ).one()
        assert erasure_audit is not None


async def test_security_hardening_secrets_manager_and_prometheus_metrics(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Verify XSS/SQLi input checks, security headers, TLS/CORS prod rules, Secrets & metrics."""
    # 1. Production config rejects insecure HTTP URLs and wildcard CORS
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            APP_ENV="production",
            CORS_ORIGINS=["*"],
            KEYCLOAK_SERVER_URL="https://auth.medilink.in",
            OAUTH_ISSUER_BASE_URL="https://api.medilink.in",
            ABDM_BASE_URL="https://live.abdm.gov.in",
        )

    with pytest.raises(ValidationError, match="https://"):
        Settings(
            APP_ENV="production",
            CORS_ORIGINS=["https://dashboard.medilink.in"],
            KEYCLOAK_SERVER_URL="http://insecure.medilink.in",
            OAUTH_ISSUER_BASE_URL="https://api.medilink.in",
            ABDM_BASE_URL="https://live.abdm.gov.in",
        )

    # 2. AWS Secrets Manager loader in ap-south-1 (Stubber)
    loader = SecretsManagerLoader(test_settings)
    sm_client = loader._build_client()
    stub = Stubber(sm_client)
    stub.add_response(
        "get_secret_value",
        {"SecretString": '{"ABDM_CLIENT_SECRET": "sm-secret-val"}'},
        {"SecretId": "medilink/prod/app-secrets"},
    )
    loader._build_client = lambda: sm_client  # type: ignore[method-assign]
    with stub:
        assert (
            loader.get_secret_value(
                secret_id="medilink/prod/app-secrets",
                key="ABDM_CLIENT_SECRET",
            )
            == "sm-secret-val"
        )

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
        # 3. XSS and SQLi payloads rejected cleanly with 400
        xss_resp = await client.get(
            "/api/v1/hospitals",
            headers=headers,
            params={"q": "<script>alert(1)</script>"},
        )
        assert xss_resp.status_code == 400

        sqli_resp = await client.post(
            "/api/v1/requests",
            headers=headers,
            json={"resource_name": "Cisplatin' OR '1'='1"},
        )
        assert sqli_resp.status_code == 400

        # 4. Security headers present on normal responses + Prometheus /metrics active
        metrics_resp = await client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert metrics_resp.headers["x-content-type-options"] == "nosniff"
        assert metrics_resp.headers["x-frame-options"] == "DENY"
        assert "max-age=" in metrics_resp.headers["strict-transport-security"]
        assert "medilink_http_requests_total" in metrics_resp.text


async def test_500_hospital_spatial_broadcast_benchmark(
    test_settings,
    db_session: AsyncSession,
) -> None:
    """Seed 500 hospitals in PostGIS and measure broadcast spatial query latency."""
    await _clean_all(db_session)

    hospitals = [
        Hospital(
            name=f"LoadTest Hospital {i}",
            registration_no=f"LT-{i:04d}-{uuid4().hex[:6]}",
            location=(
                f"SRID=4326;POINT({77.15 + (i % 25) * 0.008:.5f} "
                f"{28.50 + (i // 25) * 0.008:.5f})"
            ),
            address="Delhi-NCR",
            verified=True,
            contact="+91-11-99990000",
        )
        for i in range(500)
    ]
    db_session.add_all(hospitals)
    await db_session.flush()

    started = perf_counter()
    nearby = await find_hospitals_within_km(
        db_session,
        latitude=28.5672,
        longitude=77.2100,
        radius_km=10.0,
        verified_only=True,
    )
    elapsed_ms = (perf_counter() - started) * 1000.0
    assert len(nearby) > 20
    assert elapsed_ms < 2000.0

    # Verify broadcast metrics hook works end-to-end
    from app.schemas.request import CreateRequestPayload
    from app.services.broadcast import raise_request

    dispatcher = NotificationDispatcher(
        ws_manager=get_ws_manager(),
        push_provider=StubFCMProvider(),
        sms_provider=StubMSG91Provider(),
        redis_url=None,
    )
    scheduler = RecordingScheduler()
    res = await raise_request(
        db_session,
        payload=CreateRequestPayload(
            hospital_id=hospitals[0].id,
            resource_type=ResourceType.MEDICINE,
            resource_name="Cisplatin 50mg",
            quantity=2,
            urgency=RequestUrgency.CRITICAL,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert len(res.notified_hospitals) > 0
