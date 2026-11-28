"""AWS Secrets Manager loader (ap-south-1) with TTL cache and dev/test env fallback."""

from __future__ import annotations

import json
import time
from threading import Lock
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import ALLOWED_INDIA_REGIONS, Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class SecretsManagerLoader:
    """Loads secret bundles from AWS Secrets Manager in India with cached fallback."""

    def __init__(self, settings: Settings, ttl_seconds: int = 300) -> None:
        self._settings = settings
        self._ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = Lock()

    def _build_client(self):
        if self._settings.AWS_REGION not in ALLOWED_INDIA_REGIONS:
            raise ValueError(
                f"Secrets Manager must reside in India ({sorted(ALLOWED_INDIA_REGIONS)})."
            )
        kwargs: dict[str, Any] = {"region_name": self._settings.AWS_REGION}
        if self._settings.AWS_ENDPOINT_URL:
            kwargs["endpoint_url"] = self._settings.AWS_ENDPOINT_URL
        if self._settings.AWS_ACCESS_KEY_ID and self._settings.AWS_SECRET_ACCESS_KEY:
            kwargs["aws_access_key_id"] = self._settings.AWS_ACCESS_KEY_ID
            kwargs["aws_secret_access_key"] = self._settings.AWS_SECRET_ACCESS_KEY
        return boto3.client("secretsmanager", **kwargs)

    def get_secret_bundle(self, secret_id: str) -> dict[str, Any]:
        """Fetch and parse JSON secret payload, caching for `ttl_seconds`."""
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(secret_id)
            if cached and now < cached[0]:
                return dict(cached[1])

        try:
            client = self._build_client()
            response = client.get_secret_value(SecretId=secret_id)
            raw = response.get("SecretString") or "{}"
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                parsed = {"value": parsed}
            with self._lock:
                self._cache[secret_id] = (now + self._ttl_seconds, parsed)
            return dict(parsed)
        except (BotoCoreError, ClientError, ValueError, OSError) as exc:
            if self._settings.APP_ENV == "production":
                raise RuntimeError(
                    f"Failed to retrieve mandatory secret '{secret_id}' from AWS Secrets Manager."
                ) from exc
            logger.warning(
                "secrets_manager_dev_fallback",
                secret_id=secret_id,
                error=str(exc),
            )
            return {}

    def get_secret_value(
        self,
        *,
        secret_id: str | None,
        key: str,
        fallback: str | None = None,
    ) -> str | None:
        """Read a single secret key from Secrets Manager or fall back in non-prod."""
        if not secret_id:
            return fallback
        bundle = self.get_secret_bundle(secret_id)
        value = bundle.get(key)
        return str(value) if value is not None else fallback


_default_loader: SecretsManagerLoader | None = None
_loader_lock = Lock()


def get_secrets_loader(settings: Settings | None = None) -> SecretsManagerLoader:
    """Return shared SecretsManagerLoader instance."""
    global _default_loader
    resolved = settings or get_settings()
    with _loader_lock:
        if _default_loader is None:
            _default_loader = SecretsManagerLoader(resolved)
        return _default_loader
