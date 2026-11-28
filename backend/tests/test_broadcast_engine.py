"""Integration tests for broadcast engine, ring expansion, edge cases, and audits."""

from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditEvent,
    Hospital,
    RequestNotification,
    RequestStatus,
    RequestUrgency,
    ResourceType,
    ResponseStatus,
)
from app.schemas.request import (
    CloseRequestPayload,
    CreateRequestPayload,
    RespondRequestPayload,
)
from app.services.broadcast import (
    ConflictError,
    close_request,
    process_radius_expansion_step,
    raise_request,
    respond_to_request,
)
from app.services.notifications import (
    NotificationDispatcher,
    StubFCMProvider,
    StubMSG91Provider,
    WebSocketConnectionManager,
)


@dataclass
class RecordingScheduler:
    """In-memory ExpansionScheduler capturing scheduled countdown jobs."""

    scheduled: list[tuple[UUID, float, int]] = field(default_factory=list)

    def schedule_expansion(
        self,
        *,
        request_id: UUID,
        expected_radius_km: float,
        countdown_seconds: int,
    ) -> None:
        self.scheduled.append((request_id, expected_radius_km, countdown_seconds))


class FakeWebSocket:
    """Minimal async WebSocket test double recording delivered JSON alerts."""

    def __init__(self) -> None:
        self.accepted = False
        self.messages: list[dict] = []

    async def accept(self) -> None:
        self.accepted = True

    async def send_json(self, data: dict) -> None:
        self.messages.append(data)


def _make_dispatcher() -> tuple[
    NotificationDispatcher,
    WebSocketConnectionManager,
    StubFCMProvider,
    StubMSG91Provider,
]:
    ws_manager = WebSocketConnectionManager()
    fcm = StubFCMProvider(server_key="test-fcm-key")
    msg91 = StubMSG91Provider(auth_key="test-msg91-key")
    dispatcher = NotificationDispatcher(
        ws_manager=ws_manager,
        push_provider=fcm,
        sms_provider=msg91,
        redis_url=None,
    )
    return dispatcher, ws_manager, fcm, msg91


async def _insert_hospital(
    session: AsyncSession,
    *,
    name: str,
    lat: float,
    lon: float,
    verified: bool = True,
) -> Hospital:
    hospital = Hospital(
        name=name,
        registration_no=f"PH2-REG-{uuid4().hex[:10]}",
        location=f"SRID=4326;POINT({lon} {lat})",
        address="Delhi-NCR",
        verified=verified,
        contact=f"+91-9810{uuid4().int % 1000000:06d}",
    )
    session.add(hospital)
    await session.flush()
    return hospital


async def _clear_hospitals(session: AsyncSession) -> None:
    """Clear seeded rows inside the rolled-back test transaction for deterministic rings."""
    await session.execute(text("DELETE FROM audit_events"))
    await session.execute(text("DELETE FROM fhir_resources"))
    await session.execute(text("DELETE FROM patient_reports"))
    await session.execute(text("DELETE FROM patient_link_requests"))
    await session.execute(text("DELETE FROM patient_consents"))
    await session.execute(text("DELETE FROM request_notifications"))
    await session.execute(text("DELETE FROM request_responses"))
    await session.execute(text("DELETE FROM requests"))
    await session.execute(text("DELETE FROM hospital_users"))
    await session.execute(text("DELETE FROM hospitals"))


async def test_ignored_request_expands_3_rings_then_accepted(
    db_session: AsyncSession,
) -> None:
    """Simulate an ignored request expanding 5 -> 10 -> 25 km, then accepted in ring 3."""
    await _clear_hospitals(db_session)
    dispatcher, ws_manager, fcm, msg91 = _make_dispatcher()
    scheduler = RecordingScheduler()

    # Origin hospital at AIIMS Delhi (28.5672, 77.2100)
    requester = await _insert_hospital(
        db_session,
        name="Requester AIIMS",
        lat=28.5672,
        lon=77.2100,
        verified=True,
    )
    # Ring 1 (<= 5 km): ~1.2 km away, has active WebSocket
    ring1_hosp = await _insert_hospital(
        db_session,
        name="Ring 1 Hospital",
        lat=28.5770,
        lon=77.2100,
        verified=True,
    )
    # Unverified hospital within 2 km -> must NEVER be notified
    unverified_hosp = await _insert_hospital(
        db_session,
        name="Unverified Clinic",
        lat=28.5700,
        lon=77.2120,
        verified=False,
    )
    # Ring 2 (5 - 10 km): ~7.8 km away
    ring2_hosp = await _insert_hospital(
        db_session,
        name="Ring 2 Hospital",
        lat=28.6370,
        lon=77.2100,
        verified=True,
    )
    # Ring 3 (10 - 25 km): ~18.0 km away, NO WebSocket connection (tests fallback edge case)
    ring3_hosp = await _insert_hospital(
        db_session,
        name="Ring 3 Hospital",
        lat=28.4395,
        lon=77.0406,
        verified=True,
    )
    # Ring 4 (> 25 km): ~35 km away -> must NOT be notified during 3-ring flow
    ring4_hosp = await _insert_hospital(
        db_session,
        name="Ring 4 Far Hospital",
        lat=28.8800,
        lon=77.2100,
        verified=True,
    )

    requester_ws = FakeWebSocket()
    ring1_ws = FakeWebSocket()
    await ws_manager.connect(requester.id, requester_ws)
    await ws_manager.connect(ring1_hosp.id, ring1_ws)

    # 1. Raise MEDIUM request -> starts at 5 km, notifies ONLY ring1_hosp
    raised = await raise_request(
        db_session,
        payload=CreateRequestPayload(
            hospital_id=requester.id,
            resource_type=ResourceType.MEDICINE,
            resource_name="Docetaxel 80mg",
            quantity=3,
            urgency=RequestUrgency.MEDIUM,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    req = raised.request
    assert req.status == RequestStatus.OPEN
    assert req.current_radius_km == 5.0
    assert [h.hospital.id for h in raised.notified_hospitals] == [ring1_hosp.id]
    assert len(ring1_ws.messages) == 1
    assert scheduler.scheduled[-1] == (req.id, 5.0, 600)

    # Ring 1 hospital ignores; Ring 2 is not notified yet.
    # 2. Celery step 1: 5 -> 10 km, notifies ONLY ring2_hosp
    step1 = await process_radius_expansion_step(
        db_session,
        request_id=req.id,
        expected_radius_km=5.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert step1.action == "expanded"
    assert step1.new_radius_km == 10.0
    assert step1.newly_notified_hospital_ids == [ring2_hosp.id]
    assert len(ring1_ws.messages) == 1  # NOT re-notified!
    assert scheduler.scheduled[-1] == (req.id, 10.0, 600)

    # Ring 2 declines -> request remains OPEN
    await respond_to_request(
        db_session,
        request_id=req.id,
        payload=RespondRequestPayload(
            responding_hospital_id=ring2_hosp.id,
            status=ResponseStatus.DECLINED,
            note="Out of stock",
        ),
        dispatcher=dispatcher,
    )
    await db_session.refresh(req)
    assert req.status == RequestStatus.OPEN

    # 3. Celery step 2 (3rd ring total): 10 -> 25 km, notifies ONLY ring3_hosp
    step2 = await process_radius_expansion_step(
        db_session,
        request_id=req.id,
        expected_radius_km=10.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert step2.action == "expanded"
    assert step2.new_radius_km == 25.0
    assert step2.newly_notified_hospital_ids == [ring3_hosp.id]
    assert scheduler.scheduled[-1] == (req.id, 25.0, 600)

    # Ring 3 (which has NO WebSocket) still got FCM + MSG91 stub notifications
    fcm_targets = {m["hospital_id"] for m in fcm.sent_messages}
    msg91_targets = {m["hospital_id"] for m in msg91.sent_messages}
    assert str(ring3_hosp.id) in fcm_targets
    assert str(ring3_hosp.id) in msg91_targets
    assert str(unverified_hosp.id) not in fcm_targets
    assert str(ring4_hosp.id) not in fcm_targets

    # 4. Ring 3 accepts with ETA 20 minutes
    accepted_resp = await respond_to_request(
        db_session,
        request_id=req.id,
        payload=RespondRequestPayload(
            responding_hospital_id=ring3_hosp.id,
            status=ResponseStatus.ACCEPTED,
            eta_minutes=20,
            note="3 vials reserved",
        ),
        dispatcher=dispatcher,
    )
    assert accepted_resp.status == ResponseStatus.ACCEPTED
    assert accepted_resp.eta_minutes == 20

    await db_session.refresh(req)
    assert req.status == RequestStatus.ACCEPTED
    assert requester_ws.messages[-1]["event_type"] == "request_accepted"
    assert requester_ws.messages[-1]["extra"]["eta_minutes"] == 20

    # 5. Stale Celery expansion scheduled at 25 km stops cleanly without expanding
    post_accept_step = await process_radius_expansion_step(
        db_session,
        request_id=req.id,
        expected_radius_km=25.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert post_accept_step.action == "stopped_accepted"

    # 6. Verify notification table has exactly 1 row per notified hospital
    notifs = (
        await db_session.scalars(
            select(RequestNotification).where(RequestNotification.request_id == req.id)
        )
    ).all()
    assert {n.hospital_id for n in notifs} == {
        ring1_hosp.id,
        ring2_hosp.id,
        ring3_hosp.id,
    }

    # 7. Verify complete audit_events sequence
    audit_types = (
        await db_session.scalars(
            select(AuditEvent.event_type)
            .where(AuditEvent.entity_id == req.id)
            .order_by(AuditEvent.created_at.asc())
        )
    ).all()
    assert audit_types == [
        "raised",
        "notified",
        "radius_expanded",
        "notified",
        "declined",
        "radius_expanded",
        "notified",
        "accepted",
    ]


async def test_duplicate_accept_conflict_and_idempotent_retry(
    db_session: AsyncSession,
) -> None:
    """Second hospital accepting gets ConflictError (409); winner retry is idempotent."""
    await _clear_hospitals(db_session)
    dispatcher, *_ = _make_dispatcher()
    scheduler = RecordingScheduler()

    requester = await _insert_hospital(db_session, name="Req", lat=28.5672, lon=77.2100)
    hosp_a = await _insert_hospital(db_session, name="Hosp A", lat=28.5700, lon=77.2100)
    hosp_b = await _insert_hospital(db_session, name="Hosp B", lat=28.5710, lon=77.2120)

    raised = await raise_request(
        db_session,
        payload=CreateRequestPayload(
            hospital_id=requester.id,
            resource_type=ResourceType.BLOOD,
            resource_name="O-Negative RBC",
            quantity=2,
            urgency=RequestUrgency.CRITICAL,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    req_id = raised.request.id
    assert raised.request.current_radius_km == 10.0

    first_accept = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.ACCEPTED,
            eta_minutes=15,
        ),
        dispatcher=dispatcher,
    )

    # Idempotent retry from hosp_a returns same response
    retry_accept = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.ACCEPTED,
            eta_minutes=15,
        ),
        dispatcher=dispatcher,
    )
    assert retry_accept.id == first_accept.id

    # Duplicate accept from hosp_b raises ConflictError
    with pytest.raises(ConflictError, match="already been accepted"):
        await respond_to_request(
            db_session,
            request_id=req_id,
            payload=RespondRequestPayload(
                responding_hospital_id=hosp_b.id,
                status=ResponseStatus.ACCEPTED,
                eta_minutes=10,
            ),
            dispatcher=dispatcher,
        )


async def test_closed_request_stops_running_job_and_idempotent_expansion(
    db_session: AsyncSession,
) -> None:
    """Closing a request stops queued expansion jobs; duplicate expansion step is a noop."""
    await _clear_hospitals(db_session)
    dispatcher, *_ = _make_dispatcher()
    scheduler = RecordingScheduler()

    requester = await _insert_hospital(db_session, name="Req", lat=28.5672, lon=77.2100)
    raised = await raise_request(
        db_session,
        payload=CreateRequestPayload(
            hospital_id=requester.id,
            resource_type=ResourceType.EQUIPMENT,
            resource_name="Portable Ventilator",
            quantity=1,
            urgency=RequestUrgency.LOW,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    req_id = raised.request.id

    # Expand 5 -> 10
    first_expand = await process_radius_expansion_step(
        db_session,
        request_id=req_id,
        expected_radius_km=5.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert first_expand.action == "expanded"

    # Idempotent retry of same step (expected_radius_km=5.0) is a safe noop
    duplicate_expand = await process_radius_expansion_step(
        db_session,
        request_id=req_id,
        expected_radius_km=5.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert duplicate_expand.action == "stale_noop"

    # Close request, then queued job for 10.0 km fires -> stops cleanly
    closed_req = await close_request(
        db_session,
        request_id=req_id,
        payload=CloseRequestPayload(hospital_id=requester.id),
    )
    assert closed_req.status == RequestStatus.CLOSED

    after_close = await process_radius_expansion_step(
        db_session,
        request_id=req_id,
        expected_radius_km=10.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert after_close.action == "stopped_closed"


async def test_request_expires_at_max_radius_and_notifies_requester(
    db_session: AsyncSession,
) -> None:
    """Unanswered critical request expands 10 -> 25 -> 50 -> 100 km, then expires."""
    await _clear_hospitals(db_session)
    dispatcher, ws_manager, fcm, msg91 = _make_dispatcher()
    scheduler = RecordingScheduler()

    requester = await _insert_hospital(db_session, name="Req", lat=28.5672, lon=77.2100)
    req_ws = FakeWebSocket()
    await ws_manager.connect(requester.id, req_ws)

    raised = await raise_request(
        db_session,
        payload=CreateRequestPayload(
            hospital_id=requester.id,
            resource_type=ResourceType.BED,
            resource_name="ICU Ventilator Bed",
            quantity=1,
            urgency=RequestUrgency.CRITICAL,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    req_id = raised.request.id

    for expected_radius in (10.0, 25.0, 50.0):
        step = await process_radius_expansion_step(
            db_session,
            request_id=req_id,
            expected_radius_km=expected_radius,
            dispatcher=dispatcher,
            scheduler=scheduler,
        )
        assert step.action == "expanded"

    # At 100 km with no response, next timeout expires the request
    final_step = await process_radius_expansion_step(
        db_session,
        request_id=req_id,
        expected_radius_km=100.0,
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert final_step.action == "expired"

    await db_session.refresh(raised.request)
    assert raised.request.status == RequestStatus.EXPIRED
    assert req_ws.messages[-1]["event_type"] == "request_expired"
    assert any(m["data"]["event_type"] == "request_expired" for m in fcm.sent_messages)
    assert any("expired" in m["message"].lower() for m in msg91.sent_messages)


async def test_hospital_can_edit_decline_and_revert_acceptance(
    db_session: AsyncSession,
) -> None:
    """Hospitals can edit decline notes, switch decline -> accept, update ETA, or revert."""
    await _clear_hospitals(db_session)
    dispatcher, ws_manager, _, _ = _make_dispatcher()
    scheduler = RecordingScheduler()

    requester = await _insert_hospital(db_session, name="Req", lat=28.5672, lon=77.2100)
    hosp_a = await _insert_hospital(db_session, name="Hosp A", lat=28.5700, lon=77.2100)
    hosp_b = await _insert_hospital(db_session, name="Hosp B", lat=28.5710, lon=77.2120)

    req_ws = FakeWebSocket()
    await ws_manager.connect(requester.id, req_ws)

    raised = await raise_request(
        db_session,
        payload=CreateRequestPayload(
            hospital_id=requester.id,
            resource_type=ResourceType.MEDICINE,
            resource_name="Filgrastim 300mcg",
            quantity=2,
            urgency=RequestUrgency.CRITICAL,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    req_id = raised.request.id

    # 1. Decline initially
    dec1 = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.DECLINED,
            note="Checking store",
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert dec1.status == ResponseStatus.DECLINED
    assert dec1.note == "Checking store"

    # 2. Edit decline note without forcing accept
    dec2 = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.DECLINED,
            note="Confirmed out of stock",
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert dec2.status == ResponseStatus.DECLINED
    assert dec2.note == "Confirmed out of stock"

    # 3. Change decision to accept
    acc1 = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.ACCEPTED,
            eta_minutes=25,
            note="Found reserve stock",
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert acc1.status == ResponseStatus.ACCEPTED
    assert acc1.eta_minutes == 25
    await db_session.refresh(raised.request)
    assert raised.request.status == RequestStatus.ACCEPTED

    # 4. Edit accepted ETA
    acc2 = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.ACCEPTED,
            eta_minutes=15,
            note="Express courier",
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert acc2.eta_minutes == 15
    assert acc2.note == "Express courier"

    # 5. Revert acceptance -> DECLINED reopens request so hosp_b can accept
    rev = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_a.id,
            status=ResponseStatus.DECLINED,
            note="Courier unavailable",
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert rev.status == ResponseStatus.DECLINED
    assert rev.eta_minutes is None
    await db_session.refresh(raised.request)
    assert raised.request.status == RequestStatus.OPEN
    assert req_ws.messages[-1]["event_type"] == "request_reopened"

    acc_b = await respond_to_request(
        db_session,
        request_id=req_id,
        payload=RespondRequestPayload(
            responding_hospital_id=hosp_b.id,
            status=ResponseStatus.ACCEPTED,
            eta_minutes=12,
        ),
        dispatcher=dispatcher,
        scheduler=scheduler,
    )
    assert acc_b.status == ResponseStatus.ACCEPTED
    await db_session.refresh(raised.request)
    assert raised.request.status == RequestStatus.ACCEPTED
