"""Swappable ABDM Sandbox / Production adapter for ABHA verification and Consent Manager."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated, Protocol
from uuid import UUID, uuid4

import httpx
from fastapi import Depends

from app.core.config import Settings, get_settings

ABHA_NUMBER_PATTERN = re.compile(r"^\d{2}-\d{4}-\d{4}-\d{4}$")
ABHA_ADDRESS_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{3,50}@(sbx|abdm)$")


class AbdmIntegrationError(Exception):
    """Raised when ABDM verification or Consent Manager calls fail validation or gateway."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(slots=True)
class AbhaVerificationResult:
    """Normalized response after verifying a patient's ABHA number/address."""

    verified: bool
    abha_id: str
    abha_address: str
    kyc_status: str
    sandbox_txn_id: str
    provider: str


@dataclass(slots=True)
class AbdmConsentRequestResult:
    """ABDM Consent Manager init response tracking an HIU consent artefact."""

    consent_request_id: str
    status: str
    cm_id: str
    abha_id: str
    purpose: str
    hi_types: list[str]
    expires_at: datetime
    provider: str


class ABDMAdapter(Protocol):
    """Interface allowing seamless swap between SandboxABDMAdapter and Production NHA Gateway."""

    async def verify_abha_id(
        self,
        *,
        abha_id: str,
        otp: str | None = None,
        name_hint: str | None = None,
    ) -> AbhaVerificationResult:
        """Verify an ABHA 14-digit Health ID or `@sbx`/`@abdm` address."""

    async def initiate_consent_request(
        self,
        *,
        abha_id: str,
        hospital_id: UUID,
        hospital_name: str,
        purpose: str,
        hi_types: list[str],
        expires_at: datetime,
    ) -> AbdmConsentRequestResult:
        """Send an HIU consent request to ABDM Consent Manager."""


def validate_abha_identifier(abha_id: str) -> str:
    """Validate 14-digit ABHA format (`XX-XXXX-XXXX-XXXX`) or ABHA PHR address."""
    cleaned = abha_id.strip()
    if ABHA_NUMBER_PATTERN.match(cleaned) or ABHA_ADDRESS_PATTERN.match(cleaned):
        return cleaned
    raise AbdmIntegrationError(
        status_code=422,
        detail=(
            "Invalid ABHA ID format. Expected 'XX-XXXX-XXXX-XXXX' "
            "or '<handle>@sbx' / '<handle>@abdm'."
        ),
    )


class SandboxABDMAdapter:
    """Deterministic ABDM Sandbox simulator for local development and automated tests."""

    def __init__(self, cm_id: str = "sbx") -> None:
        self._cm_id = cm_id
        self.requests: dict[str, AbdmConsentRequestResult] = {}
        self._lock = Lock()

    async def verify_abha_id(
        self,
        *,
        abha_id: str,
        otp: str | None = None,
        name_hint: str | None = None,
    ) -> AbhaVerificationResult:
        normalized = validate_abha_identifier(abha_id)
        if otp is not None and otp != "123456":
            raise AbdmIntegrationError(
                status_code=401,
                detail="ABDM Sandbox OTP verification failed (expected '123456').",
            )
        handle_seed = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:10]
        abha_address = (
            normalized
            if "@" in normalized
            else f"medilink.{handle_seed}@{self._cm_id}"
        )
        return AbhaVerificationResult(
            verified=True,
            abha_id=normalized,
            abha_address=abha_address,
            kyc_status="VERIFIED_SANDBOX",
            sandbox_txn_id=str(uuid4()),
            provider="abdm-sandbox",
        )

    async def initiate_consent_request(
        self,
        *,
        abha_id: str,
        hospital_id: UUID,
        hospital_name: str,
        purpose: str,
        hi_types: list[str],
        expires_at: datetime,
    ) -> AbdmConsentRequestResult:
        normalized = validate_abha_identifier(abha_id)
        req_id = str(uuid4())
        item = AbdmConsentRequestResult(
            consent_request_id=req_id,
            status="REQUESTED",
            cm_id=self._cm_id,
            abha_id=normalized,
            purpose=purpose,
            hi_types=list(hi_types),
            expires_at=expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC),
            provider="abdm-sandbox",
        )
        with self._lock:
            self.requests[req_id] = item
        return item


class ProductionGatewayABDMAdapter:
    """NHA ABDM Gateway V3 HTTP adapter used when ABDM_MODE='production'."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._base_url = settings.ABDM_BASE_URL.rstrip("/")

    async def _fetch_gateway_token(self, client: httpx.AsyncClient) -> str:
        if not self._settings.ABDM_CLIENT_ID or not self._settings.ABDM_CLIENT_SECRET:
            raise AbdmIntegrationError(
                status_code=503,
                detail="ABDM Gateway client credentials are not configured.",
            )
        resp = await client.post(
            f"{self._base_url}/gateway/v0.5/sessions",
            json={
                "clientId": self._settings.ABDM_CLIENT_ID,
                "clientSecret": self._settings.ABDM_CLIENT_SECRET,
                "grantType": "client_credentials",
            },
            timeout=10.0,
        )
        if resp.status_code >= 400:
            raise AbdmIntegrationError(
                status_code=502,
                detail=f"ABDM Gateway session error ({resp.status_code}).",
            )
        return str(resp.json()["accessToken"])

    async def verify_abha_id(
        self,
        *,
        abha_id: str,
        otp: str | None = None,
        name_hint: str | None = None,
    ) -> AbhaVerificationResult:
        normalized = validate_abha_identifier(abha_id)
        async with httpx.AsyncClient() as client:
            token = await self._fetch_gateway_token(client)
            resp = await client.post(
                f"{self._base_url}/v3/profile/account/verify",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-CM-ID": self._settings.ABDM_CM_ID,
                },
                json={"abhaId": normalized, "otp": otp, "name": name_hint},
                timeout=10.0,
            )
            if resp.status_code >= 400:
                raise AbdmIntegrationError(
                    status_code=502,
                    detail=f"ABDM ABHA verification failed ({resp.status_code}).",
                )
            data = resp.json()
            return AbhaVerificationResult(
                verified=bool(data.get("verified", True)),
                abha_id=normalized,
                abha_address=str(data.get("abhaAddress") or normalized),
                kyc_status=str(data.get("kycStatus") or "VERIFIED"),
                sandbox_txn_id=str(data.get("txnId") or uuid4()),
                provider="abdm-gateway",
            )

    async def initiate_consent_request(
        self,
        *,
        abha_id: str,
        hospital_id: UUID,
        hospital_name: str,
        purpose: str,
        hi_types: list[str],
        expires_at: datetime,
    ) -> AbdmConsentRequestResult:
        normalized = validate_abha_identifier(abha_id)
        req_id = str(uuid4())
        async with httpx.AsyncClient() as client:
            token = await self._fetch_gateway_token(client)
            payload = {
                "requestId": req_id,
                "timestamp": datetime.now(UTC).isoformat(),
                "consent": {
                    "purpose": {"text": purpose, "code": "CAREMGT"},
                    "patient": {"id": normalized},
                    "hiu": {"id": str(hospital_id), "name": hospital_name},
                    "hiTypes": hi_types,
                    "permission": {
                        "accessMode": "VIEW",
                        "dataEraseAt": expires_at.isoformat(),
                    },
                },
            }
            resp = await client.post(
                f"{self._base_url}/v0.5/consent-requests/init",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-CM-ID": self._settings.ABDM_CM_ID,
                },
                json=payload,
                timeout=10.0,
            )
            if resp.status_code >= 400:
                raise AbdmIntegrationError(
                    status_code=502,
                    detail=f"ABDM consent-requests/init failed ({resp.status_code}).",
                )
            return AbdmConsentRequestResult(
                consent_request_id=req_id,
                status="REQUESTED",
                cm_id=self._settings.ABDM_CM_ID,
                abha_id=normalized,
                purpose=purpose,
                hi_types=list(hi_types),
                expires_at=expires_at,
                provider="abdm-gateway",
            )


_sandbox_adapter: SandboxABDMAdapter | None = None
_abdm_lock = Lock()


def get_abdm_adapter(
    settings: Annotated[Settings | None, Depends(get_settings)] = None,
) -> ABDMAdapter:
    """FastAPI dependency returning swappable ABDM Sandbox or Production Gateway adapter."""
    global _sandbox_adapter
    resolved = settings or get_settings()
    if resolved.ABDM_MODE == "production":
        return ProductionGatewayABDMAdapter(resolved)
    with _abdm_lock:
        if _sandbox_adapter is None:
            _sandbox_adapter = SandboxABDMAdapter(cm_id=resolved.ABDM_CM_ID)
        return _sandbox_adapter
