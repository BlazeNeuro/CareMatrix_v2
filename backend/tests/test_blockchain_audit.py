"""Phase 7 tests: web3.py Besu contracts, retry queue, outage resilience, public verify."""

from uuid import UUID, uuid4

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from web3 import EthereumTesterProvider, HTTPProvider, Web3

from app.api.requests import get_dispatcher, get_scheduler
from app.api.verify import _get_optional_chain_client
from app.core.config import get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import UserRole, get_jwt_verifier
from app.models import AuditEvent, Hospital, Patient, PatientReport, RequestUrgency, ResourceType
from app.services.chain import (
    BesuChainClient,
    ChainSyncService,
    deploy_medilink_contracts,
)
from app.services.crypto_storage import (
    EncryptedReportStorageService,
    InMemoryKmsS3Backend,
    get_report_storage_service,
)
from app.services.notifications import (
    NotificationDispatcher,
    StubFCMProvider,
    StubMSG91Provider,
    get_ws_manager,
)
from main import create_app
from tests.test_broadcast_engine import RecordingScheduler


async def _clean_all_audit_tables(db_session: AsyncSession) -> None:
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


async def test_web3_sync_and_public_verification_endpoints(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
    monkeypatch,
) -> None:
    """Anchor request, consent, and report events on EVM and verify public proof APIs."""
    await _clean_all_audit_tables(db_session)

    # Boot real in-memory EVM + deploy compiled Solidity contracts
    w3 = Web3(EthereumTesterProvider())
    addresses = deploy_medilink_contracts(w3)
    chain_client = BesuChainClient(w3=w3, addresses=addresses)
    sync_service = ChainSyncService(chain_client=chain_client, settings=test_settings)

    requester = Hospital(
        name="Chain Origin Hospital",
        registration_no=f"CHN-ORG-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Delhi",
        verified=True,
        contact="+91-11-10101010",
    )
    responder = Hospital(
        name="Chain Accept Hospital",
        registration_no=f"CHN-ACC-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2058 28.5681)",
        address="Delhi",
        verified=True,
        contact="+91-11-20202020",
    )
    patient = Patient(
        name="Deepak Joshi",
        phone="+919844445555",
        keycloak_sub=f"kc-deepak-{uuid4().hex[:6]}",
    )
    db_session.add_all([requester, responder, patient])
    await db_session.flush()

    storage = EncryptedReportStorageService(InMemoryKmsS3Backend(), test_settings)
    dispatcher = NotificationDispatcher(
        ws_manager=get_ws_manager(),
        push_provider=StubFCMProvider(),
        sms_provider=StubMSG91Provider(),
        redis_url=None,
    )
    scheduler = RecordingScheduler()

    async def _override_db():
        yield db_session

    monkeypatch.setattr("app.api.reports.get_besu_chain_client", lambda *_a, **_kw: chain_client)

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier
    app.dependency_overrides[get_report_storage_service] = lambda: storage
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_scheduler] = lambda: scheduler
    app.dependency_overrides[_get_optional_chain_client] = lambda: chain_client

    req_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.SYSTEM_ALL_READ.value, SmartScope.SYSTEM_ALL_WRITE.value],
        hospital_id=requester.id,
    )
    resp_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.SYSTEM_ALL_READ.value, SmartScope.SYSTEM_ALL_WRITE.value],
        hospital_id=responder.id,
    )
    pat_headers = auth_authority.make_headers(
        realm="patients",
        roles=[UserRole.PATIENT],
        scopes=[
            SmartScope.PATIENT_CONSENT_WRITE.value,
            SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
        ],
        patient_id=patient.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Raise, accept, and close emergency request
        create_req = await client.post(
            "/api/v1/requests",
            headers=req_headers,
            json={
                "hospital_id": str(requester.id),
                "resource_type": ResourceType.MEDICINE.value,
                "resource_name": "Imatinib 400mg",
                "quantity": 3,
                "urgency": RequestUrgency.CRITICAL.value,
            },
        )
        assert create_req.status_code == 201
        request_id = UUID(create_req.json()["id"])

        assert (
            await client.post(
                f"/api/v1/requests/{request_id}/respond",
                headers=resp_headers,
                json={
                    "responding_hospital_id": str(responder.id),
                    "status": "accepted",
                    "eta_minutes": 12,
                },
            )
        ).status_code == 200

        assert (
            await client.post(
                f"/api/v1/requests/{request_id}/close",
                headers=req_headers,
                json={"hospital_id": str(requester.id)},
            )
        ).status_code == 200

        # 2. Grant DPDP consent + upload encrypted report
        consent_resp = await client.post(
            "/api/v1/patient/consents",
            headers=pat_headers,
            json={
                "patient_id": str(patient.id),
                "hospital_id": str(requester.id),
                "purpose": "oncology_prescription",
                "expires_in_hours": 24,
            },
        )
        assert consent_resp.status_code == 201
        consent_id = UUID(consent_resp.json()["id"])

        up_resp = await client.post(
            "/api/v1/reports/upload",
            headers=req_headers,
            data={
                "patient_id": str(patient.id),
                "hospital_id": str(requester.id),
                "title": "Oncology Prescription PDF",
                "summary": "Encrypted S3 file",
            },
            files={"file": ("rx.pdf", b"%PDF-1.7\nImatinib Rx", "application/pdf")},
        )
        assert up_resp.status_code == 201
        report_id = UUID(up_resp.json()["id"])

        # 3. Drain retry queue -> anchors request, consent, and report onto EVM
        stats = await sync_service.process_pending_batch(db_session)
        assert stats["synced"] >= 5

        db_report = await db_session.get(PatientReport, report_id)
        assert db_report is not None
        assert db_report.chain_tx_hash is not None
        assert db_report.chain_tx_hash.startswith("0x")

        consent_proof = chain_client.get_consent_proof(consent_id)
        assert consent_proof["exists"] is True
        assert consent_proof["active"] is True

        # 4. Public verification endpoints (unauthenticated, zero PII)
        pub_req = await client.get(f"/api/v1/verify/request/{request_id}")
        assert pub_req.status_code == 200
        req_proof = pub_req.json()
        assert req_proof["verified_on_chain"] is True
        assert req_proof["on_chain_proof"]["closed"] is True
        assert req_proof["on_chain_proof"]["event_count"] == 3
        assert any(a["chain_tx_hash"] for a in req_proof["audit_trail"])

        pub_rep = await client.get(f"/api/v1/verify/report/{report_id}")
        assert pub_rep.status_code == 200
        rep_proof = pub_rep.json()
        assert rep_proof["verified_on_chain"] is True
        assert rep_proof["chain_tx_hash"] == db_report.chain_tx_hash
        assert rep_proof["on_chain_proof"]["hash_matches"] is True
        assert "Deepak" not in pub_rep.text
        assert "+919844445555" not in pub_rep.text

        # 5. Integrity verify automatically cross-checks on-chain ReportRegistry hash
        int_verify = await client.get(
            f"/api/v1/reports/{report_id}/verify",
            headers=req_headers,
        )
        assert int_verify.status_code == 200
        assert int_verify.json()["integrity_verified"] is True
        assert int_verify.json()["on_chain_sha256"] == db_report.sha256_hash


async def test_chain_outage_never_blocks_app_flow_and_recovers_via_retry_queue(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Besu outage must not block core APIs; pending audit events backfill on recovery."""
    await _clean_all_audit_tables(db_session)

    # Live EVM (used to load contract addresses & test recovery later)
    live_w3 = Web3(EthereumTesterProvider())
    addresses = deploy_medilink_contracts(live_w3)

    # Dead Besu RPC client (unreachable closed port -> simulates chain outage)
    dead_w3 = Web3(HTTPProvider("http://127.0.0.1:18545", request_kwargs={"timeout": 1}))
    dead_client = BesuChainClient(
        w3=dead_w3,
        addresses=addresses,
        sender_address=live_w3.eth.accounts[0],
    )
    failing_sync = ChainSyncService(chain_client=dead_client, settings=test_settings)

    hosp = Hospital(
        name="Outage Resilient Hospital",
        registration_no=f"OUT-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Delhi",
        verified=True,
        contact="+91-11-40404040",
    )
    db_session.add(hosp)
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
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier
    app.dependency_overrides[get_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_scheduler] = lambda: scheduler
    app.dependency_overrides[_get_optional_chain_client] = lambda: dead_client

    hosp_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.SYSTEM_ALL_READ.value, SmartScope.SYSTEM_ALL_WRITE.value],
        hospital_id=hosp.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Core request creation succeeds normally even while chain is down
        create_resp = await client.post(
            "/api/v1/requests",
            headers=hosp_headers,
            json={
                "hospital_id": str(hosp.id),
                "resource_type": ResourceType.BLOOD.value,
                "resource_name": "O-Negative Packed RBC",
                "quantity": 2,
                "urgency": RequestUrgency.MEDIUM.value,
            },
        )
        assert create_resp.status_code == 201
        request_id = UUID(create_resp.json()["id"])

        # 2. Retry worker encounters Besu outage -> schedules retry cleanly without crashing
        outage_stats = await failing_sync.process_pending_batch(db_session)
        assert outage_stats["requeued"] == 1
        assert outage_stats["synced"] == 0

        raised_event = (
            await db_session.scalars(
                select(AuditEvent).where(
                    AuditEvent.entity_type == "request",
                    AuditEvent.entity_id == request_id,
                    AuditEvent.event_type == "raised",
                )
            )
        ).one()
        assert raised_event.chain_sync_status == "pending"
        assert raised_event.chain_attempts == 1
        assert raised_event.chain_next_retry_at is not None
        assert raised_event.chain_last_error is not None

        # Public verify degrades cleanly while chain is down
        offline_verify = await client.get(f"/api/v1/verify/request/{request_id}")
        assert offline_verify.status_code == 200
        assert offline_verify.json()["chain_reachable"] is False

        # 3. Chain recovers -> retry queue backfills the queued event
        raised_event.chain_next_retry_at = None
        await db_session.commit()

        healthy_client = BesuChainClient(w3=live_w3, addresses=addresses)
        recovered_sync = ChainSyncService(chain_client=healthy_client, settings=test_settings)
        recovery_stats = await recovered_sync.process_pending_batch(db_session)
        assert recovery_stats["synced"] == 1

        await db_session.refresh(raised_event)
        assert raised_event.chain_sync_status == "synced"
        assert raised_event.chain_tx_hash is not None
        assert healthy_client.get_request_proof(request_id)["exists"] is True
