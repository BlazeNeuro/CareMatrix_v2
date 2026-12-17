"""WebSocket endpoint streaming live hospital alerts with JWT verification."""

import asyncio
import contextlib
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.security import (
    MultiRealmJWKSVerifier,
    UserRole,
    extract_user_from_claims,
    get_jwt_verifier,
)
from app.services.notifications import (
    FEED_EVENTS_CHANNEL,
    get_worker_id,
    get_ws_manager,
    hospital_alert_channel,
)

router = APIRouter()
logger = get_logger(__name__)


async def _relay_redis_alerts(
    *,
    redis_url: str,
    hospital_id: UUID,
    websocket: WebSocket,
    send_lock: asyncio.Lock,
) -> None:
    """Forward cross-process Redis Pub/Sub alerts and feed events to this hospital's WS."""
    channels = (hospital_alert_channel(hospital_id), FEED_EVENTS_CHANNEL)
    worker_id = get_worker_id()
    hospital_id_str = str(hospital_id)

    while True:
        client: Redis | None = None
        pubsub = None
        try:
            client = Redis.from_url(redis_url, socket_connect_timeout=2)
            pubsub = client.pubsub()
            await pubsub.subscribe(*channels)
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                raw_data = message.get("data")
                if isinstance(raw_data, bytes):
                    raw_data = raw_data.decode("utf-8")
                if not isinstance(raw_data, str):
                    continue
                payload = json.loads(raw_data)
                if payload.pop("_origin_worker_id", None) == worker_id:
                    continue
                excluded = payload.pop("_exclude_hospital_ids", None)
                if isinstance(excluded, list) and hospital_id_str in excluded:
                    continue
                async with send_lock:
                    await websocket.send_json(payload)
        except asyncio.CancelledError:
            return
        except RedisError as exc:
            logger.warning(
                "ws_redis_relay_reconnecting",
                hospital_id=hospital_id_str,
                error=str(exc),
            )
            await asyncio.sleep(2)
        except Exception as exc:  # pragma: no cover - defensive websocket relay guard
            logger.warning(
                "ws_redis_relay_stopped",
                hospital_id=hospital_id_str,
                error=str(exc),
            )
            return
        finally:
            if pubsub is not None:
                with contextlib.suppress(Exception):
                    await pubsub.unsubscribe(*channels)
                    await pubsub.aclose()
            if client is not None:
                with contextlib.suppress(Exception):
                    await client.aclose()


@router.websocket("/ws/hospitals/{hospital_id}")
async def hospital_alerts_websocket(
    websocket: WebSocket,
    hospital_id: UUID,
    settings: Annotated[Settings, Depends(get_settings)],
    verifier: Annotated[MultiRealmJWKSVerifier, Depends(get_jwt_verifier)],
    token: Annotated[str | None, Query()] = None,
) -> None:
    """Maintain an authenticated per-hospital WebSocket channel for live alerts."""
    auth_header = websocket.headers.get("authorization")
    raw_token = token
    if not raw_token and auth_header and auth_header.lower().startswith("bearer "):
        raw_token = auth_header.split(" ", 1)[1].strip()

    if not raw_token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        claims = verifier.decode_token(raw_token)
        user = extract_user_from_claims(claims, settings)
    except HTTPException:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    allowed_roles = {
        UserRole.HOSPITAL_ADMIN,
        UserRole.HOSPITAL_STAFF,
        UserRole.EXTERNAL_HIS,
    }
    if not user.roles.intersection(allowed_roles) or (
        user.hospital_id is not None and user.hospital_id != hospital_id
    ):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    manager = get_ws_manager()
    await manager.connect(hospital_id, websocket)
    send_lock = asyncio.Lock()

    relay_task: asyncio.Task[None] | None = None
    if settings.APP_ENV != "test":
        relay_task = asyncio.create_task(
            _relay_redis_alerts(
                redis_url=settings.REDIS_URL,
                hospital_id=hospital_id,
                websocket=websocket,
                send_lock=send_lock,
            )
        )

    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                async with send_lock:
                    await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        if relay_task is not None:
            relay_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await relay_task
        await manager.disconnect(hospital_id, websocket)
