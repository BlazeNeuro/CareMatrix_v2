"""Tests for hospital self-registration, local dev auth, and request raising flow."""

from uuid import uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.requests import get_dispatcher, get_scheduler
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import get_jwt_verifier
from app.services.notifications import (
    NotificationDispatcher,
    StubFCMProvider,
    StubMSG91Provider,
    get_ws_manager,
)
from main import create_app
from tests.test_broadcast_engine import RecordingScheduler


async def test_hospital_register_then_raise_request_and_dev_login(
    test_settings: Settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Registering a hospital issues a scoped JWT that can immediately raise a request."""
    await db_session.execute(text("DELETE FROM audit_events"))
    await db_session.execute(text("DELETE FROM fhir_resources"))
    await db_session.execute(text("DELETE FROM patient_reports"))
    await db_session.execute(text("DELETE FROM patient_link_requests"))
    await db_session.execute(text("DELETE FROM patient_consents"))
    await db_session.execute(text("DELETE FROM request_notifications"))
    await db_session.execute(text("DELETE FROM request_responses"))
    await db_session.execute(text("DELETE FROM requests"))
    await db_session.execute(text("DELETE FROM hospital_users"))
    await db_session.execute(text("DELETE FROM hospitals"))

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

    reg_no = f"DL-REG-{uuid4().hex[:8]}"
    admin_email = f"admin-{uuid4().hex[:6]}@metrocare.in"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Register a new hospital
        reg_resp = await client.post(
            "/api/v1/hospitals/register",
            json={
                "name": "MetroCare Oncology Centre",
                "registration_no": reg_no,
                "address": "Sector 18, Gurugram, Haryana 122015",
                "contact": "+91-124-4567890",
                "latitude": 28.4950,
                "longitude": 77.0895,
                "admin_email": admin_email,
            },
        )
        assert reg_resp.status_code == 201, reg_resp.text
        reg_data = reg_resp.json()
        hospital_id = reg_data["hospital"]["id"]
        token = reg_data["access_token"]
        assert reg_data["hospital"]["verified"] is True
        assert reg_data["email"] == admin_email

        # Step 2: Public directory includes the newly registered hospital
        dir_resp = await client.get("/api/v1/hospitals/directory")
        assert dir_resp.status_code == 200
        assert any(h["id"] == hospital_id for h in dir_resp.json())

        # Step 3: Raise a request using the token returned from registration
        req_resp = await client.post(
            "/api/v1/requests",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "hospital_id": hospital_id,
                "resource_type": "medicine",
                "resource_name": "Paclitaxel 100mg Vial",
                "quantity": 4,
                "urgency": "critical",
            },
        )
        assert req_resp.status_code == 201, req_resp.text
        assert req_resp.json()["hospital_id"] == hospital_id

        # Step 4: Duplicate registration_no is rejected
        dup_resp = await client.post(
            "/api/v1/hospitals/register",
            json={
                "name": "Duplicate Hospital",
                "registration_no": reg_no,
                "address": "Another Address",
                "contact": "+91-11-99999999",
                "latitude": 28.50,
                "longitude": 77.10,
                "admin_email": f"other-{uuid4().hex[:6]}@metrocare.in",
            },
        )
        assert dup_resp.status_code == 409

        # Step 5: Dev login works for same hospital and rejects cross-hospital email
        login_resp = await client.post(
            "/api/v1/hospitals/auth/login",
            json={"hospital_id": hospital_id, "email": admin_email},
        )
        assert login_resp.status_code == 200
        assert login_resp.json()["hospital"]["id"] == hospital_id

        second_reg = await client.post(
            "/api/v1/hospitals/register",
            json={
                "name": "Second Hospital",
                "registration_no": f"DL-REG-{uuid4().hex[:8]}",
                "address": "Noida Sector 62",
                "contact": "+91-120-2222222",
                "latitude": 28.6279,
                "longitude": 77.3649,
                "admin_email": f"chief-{uuid4().hex[:6]}@noida.in",
            },
        )
        assert second_reg.status_code == 201
        second_id = second_reg.json()["hospital"]["id"]

        cross_resp = await client.post(
            "/api/v1/hospitals/auth/login",
            json={"hospital_id": second_id, "email": admin_email},
        )
        assert cross_resp.status_code == 409


async def test_hospital_dev_endpoints_disabled_in_production(
    test_settings: Settings,
    db_session: AsyncSession,
) -> None:
    """Self-registration token issuance and dev login must return 403 in production."""
    prod_settings = test_settings.model_copy(
        update={
            "APP_ENV": "production",
            "KEYCLOAK_SERVER_URL": "https://auth.medilink.in",
            "OAUTH_ISSUER_BASE_URL": "https://api.medilink.in",
            "ABDM_BASE_URL": "https://live.abdm.gov.in",
            "CORS_ORIGINS": ["https://dashboard.medilink.in"],
        }
    )

    async def _override_db():
        yield db_session

    app = create_app(prod_settings)
    app.dependency_overrides[get_settings] = lambda: prod_settings
    app.dependency_overrides[get_db] = _override_db

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        dir_resp = await client.get("/api/v1/hospitals/directory")
        assert dir_resp.status_code == 403

        reg_resp = await client.post(
            "/api/v1/hospitals/register",
            json={
                "name": "Prod Hospital",
                "registration_no": "PROD-001",
                "address": "Mumbai",
                "contact": "+91-22-12345678",
                "latitude": 19.0760,
                "longitude": 72.8777,
                "admin_email": "admin@prodhospital.in",
            },
        )
        assert reg_resp.status_code == 403

        login_resp = await client.post(
            "/api/v1/hospitals/auth/login",
            json={"hospital_id": str(uuid4()), "email": "admin@prodhospital.in"},
        )
        assert login_resp.status_code == 403
