"""Phase 5 tests: multi-realm JWKS, RBAC, SMART scopes, HIS onboarding, rate limit, audit."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import UserRole, get_jwt_verifier
from app.models import AuditEvent, ConsentStatus, Hospital, Patient, PatientConsent
from main import create_app


async def test_multi_realm_jwks_verification_rotation_and_ttl_bounds(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Verify hospitals & patients JWKS verification, key rotation, and max TTL rejection."""
    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    hosp = Hospital(
        name="JWKS Metro Hospital",
        registration_no=f"JWKS-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="Delhi",
        verified=True,
        contact="+91-11-33334444",
    )
    patient = Patient(
        name="Sita Devi",
        phone=f"+9197{uuid4().int % 100000000:08d}",
        keycloak_sub=f"kc-sita-{uuid4().hex[:8]}",
    )
    db_session.add_all([hosp, patient])
    await db_session.flush()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Hospitals realm JWT works
        hosp_headers = auth_authority.make_headers(
            realm="hospitals",
            roles=[UserRole.HOSPITAL_STAFF],
            scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
            hospital_id=hosp.id,
        )
        ok_hosp = await client.get("/api/v1/hospitals", headers=hosp_headers)
        assert ok_hosp.status_code == 200

        # Patients realm JWT works on patient endpoint
        pat_headers = auth_authority.make_headers(
            realm="patients",
            roles=[UserRole.PATIENT],
            scopes=[SmartScope.PATIENT_OBSERVATION_READ.value],
            patient_id=patient.id,
        )
        ok_pat = await client.get(
            "/patient/reports",
            headers=pat_headers,
            params={"patient_id": str(patient.id)},
        )
        assert ok_pat.status_code == 200

        # Rotate hospitals keypair -> verifier automatically re-fetches JWKS on new kid
        auth_authority.rotate_realm_key("hospitals", "hospitals-key-2")
        rotated_headers = auth_authority.make_headers(
            realm="hospitals",
            roles=[UserRole.HOSPITAL_STAFF],
            scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
            kid="hospitals-key-2",
        )
        ok_rotated = await client.get("/api/v1/hospitals", headers=rotated_headers)
        assert ok_rotated.status_code == 200
        assert len(auth_authority.jwks_requests) >= 3

        # Reject token exceeding MAX_TOKEN_TTL_SECONDS (900s)
        over_ttl_headers = auth_authority.make_headers(
            realm="hospitals",
            roles=[UserRole.HOSPITAL_STAFF],
            scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
            ttl_seconds=3600,
        )
        bad_ttl = await client.get("/api/v1/hospitals", headers=over_ttl_headers)
        assert bad_ttl.status_code == 401
        assert "max allowed TTL" in bad_ttl.json()["detail"]


async def test_developer_onboarding_client_credentials_rotation_and_revocation(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Exercise full HIS onboarding: register, token exchange, SMART scopes, rotate, revoke."""
    await db_session.execute(text("DELETE FROM external_oauth_clients"))
    await db_session.execute(text("DELETE FROM patient_consents"))
    await db_session.execute(text("DELETE FROM patient_reports"))
    await db_session.execute(text("DELETE FROM audit_events"))

    hosp = Hospital(
        name="Apollo Onboarding Hospital",
        registration_no=f"ONB-H-{uuid4().hex[:6]}",
        location="SRID=4326;POINT(77.2833 28.5407)",
        address="Sarita Vihar, New Delhi",
        verified=True,
        contact="+91-11-71791090",
    )
    patient = Patient(
        name="Arjun Mehta",
        phone=f"+9199{uuid4().int % 100000000:08d}",
        keycloak_sub=f"kc-arjun-{uuid4().hex[:8]}",
    )
    db_session.add_all([hosp, patient])
    await db_session.flush()

    consent = PatientConsent(
        patient_id=patient.id,
        hospital_id=hosp.id,
        purpose="emergency_care_fulfillment",
        scope="fhir:DiagnosticReport",
        status=ConsentStatus.GRANTED,
        granted_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(consent)
    await db_session.flush()

    async def _override_db():
        yield db_session

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    staff_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
        hospital_id=hosp.id,
    )
    admin_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_ADMIN],
        scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
        hospital_id=hosp.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Non-admin staff cannot register external HIS clients
        forbidden_reg = await client.post(
            "/api/v1/developer/clients",
            headers=staff_headers,
            json={
                "app_name": "MedTech EMR Bridge",
                "allowed_scopes": [SmartScope.SYSTEM_ALL_READ.value],
            },
        )
        assert forbidden_reg.status_code == 403

        # 2. Hospital admin registers external HIS client
        reg_resp = await client.post(
            "/api/v1/developer/clients",
            headers=admin_headers,
            json={
                "app_name": "MedTech HIS v4",
                "allowed_scopes": [
                    SmartScope.SYSTEM_ALL_READ.value,
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
                ],
            },
        )
        assert reg_resp.status_code == 201
        client_data = reg_resp.json()
        client_id = client_data["client_id"]
        secret_v1 = client_data["client_secret"]
        assert client_id.startswith("ml_his_")
        assert secret_v1.startswith("ml_sec_")

        # List clients never leaks secret plaintext
        list_resp = await client.get("/api/v1/developer/clients", headers=admin_headers)
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 1
        assert "client_secret" not in list_resp.json()[0]

        # 3. Disallowed scope request fails
        bad_scope_token = await client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret_v1,
                "scope": "patient/Consent.write",
            },
        )
        assert bad_scope_token.status_code == 400

        # 4. Valid Client Credentials token exchange + JWKS metadata check
        jwks_resp = await client.get("/oauth/jwks.json")
        assert jwks_resp.status_code == 200
        assert jwks_resp.json()["keys"][0]["alg"] == "RS256"

        token_resp = await client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret_v1,
                "scope": (
                    f"{SmartScope.SYSTEM_ALL_READ.value} "
                    f"{SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value}"
                ),
            },
        )
        assert token_resp.status_code == 200
        token_body = token_resp.json()
        assert token_body["expires_in"] == 900
        his_headers = {"Authorization": f"Bearer {token_body['access_token']}"}

        # 5. system/*.read satisfies hospital GET and patient Observation/Report GET
        hosp_list = await client.get("/api/v1/hospitals", headers=his_headers)
        assert hosp_list.status_code == 200

        reports_read = await client.get(
            "/patient/reports",
            headers=his_headers,
            params={"patient_id": str(patient.id)},
        )
        assert reports_read.status_code == 200

        # Missing hospital/Request.write and system/*.write must fail with 403
        missing_write_scope = await client.post(
            "/requests",
            headers=his_headers,
            json={
                "hospital_id": str(hosp.id),
                "resource_type": "medicine",
                "resource_name": "Paclitaxel",
                "quantity": 1,
                "urgency": "low",
            },
        )
        assert missing_write_scope.status_code == 403

        # patient/DiagnosticReport.write succeeds under active DPDP consent
        write_report = await client.post(
            "/patient/reports",
            headers=his_headers,
            json={
                "patient_id": str(patient.id),
                "hospital_id": str(hosp.id),
                "fhir_resource_type": "DiagnosticReport",
                "title": "HIS CBC Upload",
                "summary": "Hb 12.1 g/dL, WBC 5,900/uL",
                "report_date": datetime.now(UTC).isoformat(),
                "s3_bucket": "medilink-reports-ap-south-1",
                "s3_object_key": f"patients/{patient.id}/{uuid4()}.fhir.enc",
                "s3_region": "ap-south-1",
                "sha256_hash": "c" * 64,
            },
        )
        assert write_report.status_code == 201

        # 6. Rotate secret -> old secret rejected, new secret accepted
        rotate_resp = await client.post(
            f"/api/v1/developer/clients/{client_id}/rotate",
            headers=admin_headers,
        )
        assert rotate_resp.status_code == 200
        secret_v2 = rotate_resp.json()["client_secret"]
        assert secret_v2 != secret_v1
        assert rotate_resp.json()["secret_version"] == 2

        old_secret_resp = await client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret_v1,
            },
        )
        assert old_secret_resp.status_code == 401

        new_secret_resp = await client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret_v2,
            },
        )
        assert new_secret_resp.status_code == 200

        # 7. Revoke client -> subsequent token exchanges return 401
        revoke_resp = await client.delete(
            f"/api/v1/developer/clients/{client_id}",
            headers=admin_headers,
        )
        assert revoke_resp.status_code == 200
        assert revoke_resp.json()["is_active"] is False

        revoked_token_resp = await client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret_v2,
            },
        )
        assert revoked_token_resp.status_code == 401

        # Verify comprehensive audit_events for auth lifecycle
        auth_events = set(
            (
                await db_session.scalars(
                    select(AuditEvent.event_type).where(AuditEvent.entity_type == "auth")
                )
            ).all()
        )
        assert {
            "auth_access_denied",
            "auth_client_registered",
            "auth_token_issued",
            "auth_token_denied",
            "auth_secret_rotated",
            "auth_client_revoked",
        }.issubset(auth_events)


async def test_token_and_api_rate_limiting(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Verify /oauth/token and authenticated API routes enforce per-minute rate limits."""
    limited_settings = test_settings.model_copy(
        update={
            "RATE_LIMIT_TOKEN_PER_MINUTE": 2,
            "RATE_LIMIT_API_PER_MINUTE": 3,
        }
    )

    async def _override_db():
        yield db_session

    app = create_app(limited_settings)
    app.dependency_overrides[get_settings] = lambda: limited_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier

    headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
        sub="rate-limit-user",
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Token endpoint allows 2 requests/min then returns 429
        for _ in range(2):
            resp = await client.post(
                "/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": "nonexistent-client",
                    "client_secret": "bad-secret",
                },
            )
            assert resp.status_code == 401

        rate_limited_token = await client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "nonexistent-client",
                "client_secret": "bad-secret",
            },
        )
        assert rate_limited_token.status_code == 429

        # Authenticated API allows 3 requests/min then returns 429
        for _ in range(3):
            ok_api = await client.get("/api/v1/hospitals", headers=headers)
            assert ok_api.status_code == 200

        rate_limited_api = await client.get("/api/v1/hospitals", headers=headers)
        assert rate_limited_api.status_code == 429
