"""Fixed-window Redis rate limiter with in-memory fallback for auth and API routes."""

import time
from collections import defaultdict
from threading import Lock

from fastapi import HTTPException, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.logging import get_logger

logger = get_logger(__name__)


class RateLimiter:
    """Sliding/fixed-minute rate limiter backed by Redis with safe in-memory fallback."""

    def __init__(self) -> None:
        self._memory_buckets: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
        self._lock = Lock()

    def reset_in_memory(self) -> None:
        """Clear in-memory counters (useful between tests)."""
        with self._lock:
            self._memory_buckets.clear()

    async def check_limit(
        self,
        *,
        key: str,
        limit_per_minute: int,
        redis_url: str | None = None,
    ) -> None:
        """Enforce `limit_per_minute` requests for `key`, raising HTTP 429 when exceeded."""
        window = int(time.time() // 60)
        redis_key = f"medilink:rl:{key}:{window}"

        if redis_url:
            try:
                client = Redis.from_url(redis_url, socket_connect_timeout=1)
                try:
                    count = await client.incr(redis_key)
                    if count == 1:
                        await client.expire(redis_key, 65)
                finally:
                    await client.aclose()
                if count > limit_per_minute:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Rate limit exceeded. Retry after 60 seconds.",
                        headers={"Retry-After": "60"},
                    )
                return
            except RedisError as exc:
                logger.warning("rate_limit_redis_fallback", error=str(exc))

        with self._lock:
            prev_window, prev_count = self._memory_buckets[key]
            count = (prev_count + 1) if prev_window == window else 1
            self._memory_buckets[key] = (window, count)

        if count > limit_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Retry after 60 seconds.",
                headers={"Retry-After": "60"},
            )


_rate_limiter = RateLimiter()


def get_rate_limiter() -> RateLimiter:
    """Return shared RateLimiter instance."""
    return _rate_limiter
