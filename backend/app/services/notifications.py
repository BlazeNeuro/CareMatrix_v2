"""Hospital alert WebSocket manager and pluggable FCM / MSG91 SMS providers."""

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from fastapi import WebSocket
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.logging import get_logger

logger = get_logger(__name__)

HOSPITAL_ALERT_CHANNEL_PREFIX = "medilink:hospital:alerts:"
FEED_EVENTS_CHANNEL = "medilink:feed:events"
_WORKER_ID = uuid4().hex


def get_worker_id() -> str:
    """Return process-unique identifier used to deduplicate Redis Pub/Sub relays."""
    return _WORKER_ID


def hospital_alert_channel(hospital_id: UUID) -> str:
    """Return Redis Pub/Sub channel name for a hospital's live WebSocket alerts."""
    return f"{HOSPITAL_ALERT_CHANNEL_PREFIX}{hospital_id}"


class NotificationPayload(BaseModel):
    """Non-PHI alert payload dispatched to hospitals over WebSocket, FCM, or SMS."""

    event_type: str
    request_id: UUID
    hospital_id: UUID
    resource_type: str
    resource_name: str
    quantity: int
    urgency: str
    current_radius_km: float
    message: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    extra: dict[str, Any] = Field(default_factory=dict)


class FeedEventPayload(BaseModel):
    """Non-PHI live-feed synchronization event broadcast to connected hospitals."""

    event_type: str
    request_id: UUID
    hospital_id: UUID
    hospital_name: str | None = None
    resource_type: str
    resource_name: str
    quantity: int
    urgency: str
    status: str
    current_radius_km: float
    created_at: datetime
    expires_at: datetime
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    extra: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class DeliveryReceipt:
    """Outcome record from a single notification channel attempt."""

    channel: str
    provider: str
    delivered: bool
    message_id: str | None = None
    detail: str | None = None


class PushNotificationProvider(Protocol):
    """Interface for push notification providers (e.g., Firebase Cloud Messaging)."""

    async def send_push(
        self,
        *,
        hospital_id: UUID,
        title: str,
        body: str,
        data: dict[str, Any],
    ) -> DeliveryReceipt:
        """Send a push notification to devices registered for `hospital_id`."""


class SMSNotificationProvider(Protocol):
    """Interface for SMS notification providers (e.g., MSG91)."""

    async def send_sms(
        self,
        *,
        phone_number: str,
        hospital_id: UUID,
        message: str,
    ) -> DeliveryReceipt:
        """Send an SMS alert to a hospital's emergency contact number."""


@dataclass
class StubFCMProvider:
    """Stub FCM provider that records push deliveries without external API calls."""

    server_key: str | None = None
    sent_messages: list[dict[str, Any]] = field(default_factory=list)

    async def send_push(
        self,
        *,
        hospital_id: UUID,
        title: str,
        body: str,
        data: dict[str, Any],
    ) -> DeliveryReceipt:
        """Record a simulated FCM push notification and emit structured logs."""
        msg_id = f"fcm-stub-{uuid4().hex[:12]}"
        record = {
            "message_id": msg_id,
            "hospital_id": str(hospital_id),
            "title": title,
            "body": body,
            "data": data,
            "configured": bool(self.server_key),
        }
        self.sent_messages.append(record)
        logger.info("fcm_stub_dispatched", **record)
        return DeliveryReceipt(
            channel="push",
            provider="fcm_stub",
            delivered=True,
            message_id=msg_id,
        )


@dataclass
class StubMSG91Provider:
    """Stub MSG91 SMS provider that records SMS alerts without external API calls."""

    auth_key: str | None = None
    sender_id: str = "MEDLNK"
    sent_messages: list[dict[str, Any]] = field(default_factory=list)

    async def send_sms(
        self,
        *,
        phone_number: str,
        hospital_id: UUID,
        message: str,
    ) -> DeliveryReceipt:
        """Record a simulated MSG91 SMS delivery and emit structured logs."""
        msg_id = f"msg91-stub-{uuid4().hex[:12]}"
        record = {
            "message_id": msg_id,
            "hospital_id": str(hospital_id),
            "phone_number": phone_number,
            "sender_id": self.sender_id,
            "message": message,
            "configured": bool(self.auth_key),
        }
        self.sent_messages.append(record)
        logger.info("msg91_stub_dispatched", **record)
        return DeliveryReceipt(
            channel="sms",
            provider="msg91_stub",
            delivered=True,
            message_id=msg_id,
        )


class WebSocketConnectionManager:
    """Manages active WebSocket connections per hospital and optional Redis relay."""

    def __init__(self) -> None:
        """Initialize empty per-hospital socket registry."""
        self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, hospital_id: UUID, websocket: WebSocket) -> None:
        """Accept and register a WebSocket connection for `hospital_id`."""
        await websocket.accept()
        async with self._lock:
            self._connections[hospital_id].add(websocket)
        logger.info("hospital_ws_connected", hospital_id=str(hospital_id))

    async def disconnect(self, hospital_id: UUID, websocket: WebSocket) -> None:
        """Remove a WebSocket connection for `hospital_id`."""
        async with self._lock:
            sockets = self._connections.get(hospital_id)
            if sockets is not None:
                sockets.discard(websocket)
                if not sockets:
                    del self._connections[hospital_id]
        logger.info("hospital_ws_disconnected", hospital_id=str(hospital_id))

    async def active_count(self, hospital_id: UUID) -> int:
        """Return number of open WebSocket connections for `hospital_id`."""
        async with self._lock:
            return len(self._connections.get(hospital_id, set()))

    async def send_to_hospital(
        self,
        hospital_id: UUID,
        payload: dict[str, Any],
    ) -> int:
        """Send JSON payload to all open WebSockets for `hospital_id`.

        Gracefully handles hospitals with zero connections or dropped sockets.
        """
        async with self._lock:
            sockets = list(self._connections.get(hospital_id, set()))

        if not sockets:
            return 0

        delivered = 0
        stale: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(payload)
                delivered += 1
            except Exception as exc:  # pragma: no cover - defensive socket cleanup
                logger.warning(
                    "hospital_ws_send_failed",
                    hospital_id=str(hospital_id),
                    error=str(exc),
                )
                stale.append(ws)

        if stale:
            async with self._lock:
                active = self._connections.get(hospital_id)
                if active is not None:
                    for ws in stale:
                        active.discard(ws)
                    if not active:
                        del self._connections[hospital_id]

        return delivered

    async def broadcast_to_all(
        self,
        payload: dict[str, Any],
        *,
        exclude_hospital_ids: set[UUID] | None = None,
    ) -> int:
        """Send JSON payload to all open hospital WebSockets except excluded IDs."""
        excluded = exclude_hospital_ids or set()
        async with self._lock:
            targets = [
                (hosp_id, list(sockets))
                for hosp_id, sockets in self._connections.items()
                if hosp_id not in excluded and sockets
            ]

        delivered = 0
        stale_by_hospital: dict[UUID, list[WebSocket]] = defaultdict(list)
        for hosp_id, sockets in targets:
            for ws in sockets:
                try:
                    await ws.send_json(payload)
                    delivered += 1
                except Exception as exc:  # pragma: no cover - defensive socket cleanup
                    logger.warning(
                        "hospital_ws_broadcast_failed",
                        hospital_id=str(hosp_id),
                        error=str(exc),
                    )
                    stale_by_hospital[hosp_id].append(ws)

        if stale_by_hospital:
            async with self._lock:
                for hosp_id, stale in stale_by_hospital.items():
                    active = self._connections.get(hosp_id)
                    if active is not None:
                        for ws in stale:
                            active.discard(ws)
                        if not active:
                            del self._connections[hosp_id]

        return delivered


@dataclass
class DispatchResult:
    """Aggregated delivery receipts across WebSocket, FCM push, and MSG91 SMS."""

    hospital_id: UUID
    websocket_delivered_count: int
    push_receipt: DeliveryReceipt | None = None
    sms_receipt: DeliveryReceipt | None = None


class NotificationDispatcher:
    """Coordinates live WebSocket alerts, Redis Pub/Sub relay, FCM push, and SMS."""

    def __init__(
        self,
        *,
        ws_manager: WebSocketConnectionManager,
        push_provider: PushNotificationProvider,
        sms_provider: SMSNotificationProvider,
        redis_url: str | None = None,
    ) -> None:
        """Initialize dispatcher with WebSocket manager and pluggable providers."""
        self.ws_manager = ws_manager
        self.push_provider = push_provider
        self.sms_provider = sms_provider
        self.redis_url = redis_url

    async def _publish_redis_message(
        self,
        channel: str,
        serialized: dict[str, Any],
        *,
        exclude_hospital_ids: set[UUID] | None = None,
    ) -> None:
        """Publish a worker-tagged payload to Redis Pub/Sub for cross-process WS relay."""
        if not self.redis_url:
            return
        envelope = {
            **serialized,
            "_origin_worker_id": _WORKER_ID,
        }
        if exclude_hospital_ids:
            envelope["_exclude_hospital_ids"] = [str(hid) for hid in exclude_hospital_ids]
        try:
            client = Redis.from_url(self.redis_url, socket_connect_timeout=2)
            try:
                await client.publish(channel, json.dumps(envelope))
            finally:
                await client.aclose()
        except RedisError as exc:
            logger.warning(
                "redis_alert_publish_failed",
                channel=channel,
                error=str(exc),
            )

    async def _publish_to_redis(self, hospital_id: UUID, serialized: dict[str, Any]) -> None:
        """Publish alert to Redis Pub/Sub so cross-process workers reach WS clients."""
        await self._publish_redis_message(hospital_alert_channel(hospital_id), serialized)

    async def broadcast_feed_event(
        self,
        payload: FeedEventPayload,
        *,
        exclude_hospital_ids: set[UUID] | None = None,
    ) -> int:
        """Broadcast a non-PHI live-feed sync event to all connected hospital dashboards."""
        serialized = payload.model_dump(mode="json")
        delivered = await self.ws_manager.broadcast_to_all(
            serialized,
            exclude_hospital_ids=exclude_hospital_ids,
        )
        await self._publish_redis_message(
            FEED_EVENTS_CHANNEL,
            serialized,
            exclude_hospital_ids=exclude_hospital_ids,
        )
        return delivered

    async def dispatch_hospital_alert(
        self,
        *,
        hospital_id: UUID,
        phone_contact: str,
        payload: NotificationPayload,
    ) -> DispatchResult:
        """Deliver alert via WebSocket (plus Redis relay), FCM stub, and MSG91 SMS stub."""
        serialized = payload.model_dump(mode="json")

        ws_count = await self.ws_manager.send_to_hospital(hospital_id, serialized)
        await self._publish_to_redis(hospital_id, serialized)
        if ws_count == 0:
            logger.info(
                "hospital_no_active_ws_fallback",
                hospital_id=str(hospital_id),
                request_id=str(payload.request_id),
            )

        push_receipt: DeliveryReceipt | None = None
        try:
            push_receipt = await self.push_provider.send_push(
                hospital_id=hospital_id,
                title=f"MediLink {payload.urgency.upper()}: {payload.resource_name}",
                body=payload.message,
                data={
                    "event_type": payload.event_type,
                    "request_id": str(payload.request_id),
                    "resource_type": payload.resource_type,
                    "quantity": str(payload.quantity),
                    "current_radius_km": str(payload.current_radius_km),
                },
            )
        except Exception as exc:  # pragma: no cover - provider fault isolation
            logger.warning(
                "push_dispatch_failed",
                hospital_id=str(hospital_id),
                error=str(exc),
            )

        sms_receipt: DeliveryReceipt | None = None
        try:
            sms_receipt = await self.sms_provider.send_sms(
                phone_number=phone_contact,
                hospital_id=hospital_id,
                message=payload.message,
            )
        except Exception as exc:  # pragma: no cover - provider fault isolation
            logger.warning(
                "sms_dispatch_failed",
                hospital_id=str(hospital_id),
                error=str(exc),
            )

        return DispatchResult(
            hospital_id=hospital_id,
            websocket_delivered_count=ws_count,
            push_receipt=push_receipt,
            sms_receipt=sms_receipt,
        )


_ws_manager = WebSocketConnectionManager()
_stub_fcm = StubFCMProvider()
_stub_msg91 = StubMSG91Provider()


def get_ws_manager() -> WebSocketConnectionManager:
    """Return singleton WebSocketConnectionManager for the FastAPI process."""
    return _ws_manager


def get_notification_dispatcher(redis_url: str | None = None) -> NotificationDispatcher:
    """Return NotificationDispatcher configured with stub FCM and MSG91 providers."""
    return NotificationDispatcher(
        ws_manager=_ws_manager,
        push_provider=_stub_fcm,
        sms_provider=_stub_msg91,
        redis_url=redis_url,
    )
