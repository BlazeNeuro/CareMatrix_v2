"""API, WebSocket, and Celery task wiring tests for Phase 2 & Phase 5 auth."""

from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.requests import get_dispatcher, get_scheduler
from app.core.config import get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import UserRole, get_jwt_verifier
from app.models import Hospital, RequestStatus, RequestUrgency, ResourceType
from app.services.notifications import (
    NotificationDispatcher,
    StubFCMProvider,
    StubMSG91Provider,
    get_ws_manager,
)
from main import create_app
from tests.test_broadcast_engine import RecordingScheduler


async def test_requests_rest_endpoints_lifecycle(
    test_settings,
    auth_authority,
    db_session: AsyncSession,
) -> None:
    """Exercise POST /requests, GET /requests/{id}, /respond, and /close with JWTs."""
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

    requester = Hospital(
        name="API Requester",
        registration_no=f"API-REQ-{uuid4().hex[:8]}",
        location="SRID=4326;POINT(77.2100 28.5672)",
        address="AIIMS Road, Delhi",
        verified=True,
        contact="+91-11-11111111",
    )
    responder = Hospital(
        name="API Responder",
        registration_no=f"API-RESP-{uuid4().hex[:8]}",
        location="SRID=4326;POINT(77.2058 28.5681)",
        address="Safdarjung Enclave, Delhi",
        verified=True,
        contact="+91-11-22222222",
    )
    db_session.add_all([requester, responder])
    await db_session.flush()

    fcm = StubFCMProvider()
    msg91 = StubMSG91Provider()
    dispatcher = NotificationDispatcher(
        ws_manager=get_ws_manager(),
        push_provider=fcm,
        sms_provider=msg91,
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

    requester_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[
            SmartScope.HOSPITAL_REQUEST_READ.value,
            SmartScope.HOSPITAL_REQUEST_WRITE.value,
        ],
        hospital_id=requester.id,
    )
    responder_headers = auth_authority.make_headers(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[
            SmartScope.HOSPITAL_REQUEST_READ.value,
            SmartScope.HOSPITAL_REQUEST_WRITE.value,
        ],
        hospital_id=responder.id,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        unauth_resp = await client.post(
            "/requests",
            json={
                "hospital_id": str(requester.id),
                "resource_type": ResourceType.MEDICINE.value,
                "resource_name": "Cisplatin 50mg",
                "quantity": 5,
                "urgency": RequestUrgency.CRITICAL.value,
            },
        )
        assert unauth_resp.status_code == 401

        create_resp = await client.post(
            "/requests",
            headers=requester_headers,
            json={
                "hospital_id": str(requester.id),
                "resource_type": ResourceType.MEDICINE.value,
                "resource_name": "Cisplatin 50mg",
                "quantity": 5,
                "urgency": RequestUrgency.CRITICAL.value,
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        request_id = created["id"]
        assert created["current_radius_km"] == 10.0
        assert created["notified_hospital_count"] == 1
        assert len(scheduler.scheduled) == 1

        accept_resp = await client.post(
            f"/requests/{request_id}/respond",
            headers=responder_headers,
            json={
                "responding_hospital_id": str(responder.id),
                "status": "accepted",
                "eta_minutes": 18,
                "note": "Ready at pharmacy desk",
            },
        )
        assert accept_resp.status_code == 200
        assert accept_resp.json()["status"] == "accepted"

        detail_resp = await client.get(
            f"/requests/{request_id}",
            headers=requester_headers,
        )
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["status"] == RequestStatus.ACCEPTED.value
        assert detail["hospital_name"] == "API Requester"
        assert detail["hospital_latitude"] == 28.5672
        assert detail["hospital_longitude"] == 77.21
        assert len(detail["notified_hospitals"]) == 1
        assert detail["notified_hospitals"][0]["name"] == "API Responder"
        assert [e["event_type"] for e in detail["audit_events"]] == [
            "raised",
            "notified",
            "accepted",
        ]

        hospitals_resp = await client.get("/api/v1/hospitals", headers=requester_headers)
        assert hospitals_resp.status_code == 200
        assert len(hospitals_resp.json()) == 2

        list_resp = await client.get(
            "/requests",
            headers=responder_headers,
            params={
                "status": "accepted",
                "for_hospital_id": str(responder.id),
                "exclude_hospital_id": str(responder.id),
            },
        )
        assert list_resp.status_code == 200
        listed = list_resp.json()
        assert len(listed) == 1
        assert listed[0]["id"] == request_id
        assert listed[0]["distance_km"] is not None
        assert 0.2 <= listed[0]["distance_km"] <= 0.7

        close_resp = await client.post(
            f"/requests/{request_id}/close",
            headers=requester_headers,
            json={"hospital_id": str(requester.id)},
        )
        assert close_resp.status_code == 200
        assert close_resp.json()["status"] == RequestStatus.CLOSED.value


def test_hospital_websocket_channel_connect_and_ping(
    test_settings,
    auth_authority,
) -> None:
    """Verify per-hospital WebSocket enforces JWT auth and handles ping/pong."""
    app = create_app(test_settings)
    app.dependency_overrides[get_jwt_verifier] = lambda: auth_authority.verifier
    hospital_id = uuid4()
    ws_token = auth_authority.issue_token(
        realm="hospitals",
        roles=[UserRole.HOSPITAL_STAFF],
        scopes=[SmartScope.HOSPITAL_REQUEST_READ.value],
        hospital_id=hospital_id,
    )

    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/hospitals/{hospital_id}"):
                pass

        with client.websocket_connect(
            f"/ws/hospitals/{hospital_id}?token={ws_token}"
        ) as ws:
            ws.send_text("ping")
            assert ws.receive_text() == "pong"


def test_celery_scheduler_dispatches_expected_task_signature(monkeypatch) -> None:
    """Verify CeleryExpansionScheduler calls expand_request_radius_task.apply_async."""
    from app.services.broadcast import CeleryExpansionScheduler
    from app.workers import broadcast_tasks

    captured: dict = {}

    def _fake_apply_async(*, args, countdown):
        captured["args"] = args
        captured["countdown"] = countdown

    monkeypatch.setattr(
        broadcast_tasks.expand_request_radius_task,
        "apply_async",
        _fake_apply_async,
    )

    req_id = uuid4()
    CeleryExpansionScheduler().schedule_expansion(
        request_id=req_id,
        expected_radius_km=10.0,
        countdown_seconds=120,
    )
    assert captured == {
        "args": [str(req_id), 10.0],
        "countdown": 120,
    }


async def test_ws_manager_broadcast_feed_event_excludes_specified_hospitals() -> None:
    """Verify feed-wide WS broadcasts reach outer hospitals while respecting exclusions."""
    from datetime import UTC, datetime

    from app.services.notifications import (
        FeedEventPayload,
        NotificationDispatcher,
        StubFCMProvider,
        StubMSG91Provider,
        WebSocketConnectionManager,
    )

    class RecordingSocket:
        def __init__(self) -> None:
            self.messages: list[dict] = []

        async def accept(self) -> None:
            return None

        async def send_json(self, payload: dict) -> None:
            self.messages.append(payload)

    manager = WebSocketConnectionManager()
    requester_id = uuid4()
    ring1_id = uuid4()
    outer_id = uuid4()

    requester_ws = RecordingSocket()
    ring1_ws = RecordingSocket()
    outer_ws = RecordingSocket()

    await manager.connect(requester_id, requester_ws)
    await manager.connect(ring1_id, ring1_ws)
    await manager.connect(outer_id, outer_ws)

    dispatcher = NotificationDispatcher(
        ws_manager=manager,
        push_provider=StubFCMProvider(),
        sms_provider=StubMSG91Provider(),
        redis_url=None,
    )

    now = datetime.now(UTC)
    delivered = await dispatcher.broadcast_feed_event(
        FeedEventPayload(
            event_type="feed_request_created",
            request_id=uuid4(),
            hospital_id=requester_id,
            hospital_name="AIIMS Delhi",
            resource_type="blood",
            resource_name="O-Negative RBC",
            quantity=2,
            urgency="medium",
            status="open",
            current_radius_km=5.0,
            created_at=now,
            expires_at=now,
        ),
        exclude_hospital_ids={requester_id, ring1_id},
    )

    assert delivered == 1
    assert requester_ws.messages == []
    assert ring1_ws.messages == []
    assert len(outer_ws.messages) == 1
    assert outer_ws.messages[0]["event_type"] == "feed_request_created"
    assert outer_ws.messages[0]["hospital_name"] == "AIIMS Delhi"
