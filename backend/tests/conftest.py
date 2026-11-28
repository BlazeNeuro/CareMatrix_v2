"""Shared async pytest fixtures and OAuth2/JWKS test helpers for MediLink."""

import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.rate_limit import get_rate_limiter
from app.core.security import (
    MultiRealmJWKSVerifier,
    UserRole,
    get_oauth_signing_key_manager,
)


def _generate_rsa_material(kid: str) -> tuple[bytes, dict[str, Any]]:
    """Create an RSA-2048 private PEM and corresponding public JWK dictionary."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = kid
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_pem, public_jwk


class KeycloakTestAuthority:
    """In-process multi-realm Keycloak JWKS & RS256 token signer for tests."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.jwks_requests: list[str] = []

        hosp_pem, hosp_jwk = _generate_rsa_material("hospitals-key-1")
        pat_pem, pat_jwk = _generate_rsa_material("patients-key-1")

        self._keys: dict[str, dict[str, tuple[bytes, dict[str, Any]]]] = {
            "hospitals": {"hospitals-key-1": (hosp_pem, hosp_jwk)},
            "patients": {"patients-key-1": (pat_pem, pat_jwk)},
        }
        self.active_kids = {
            "hospitals": "hospitals-key-1",
            "patients": "patients-key-1",
        }

        hospitals_jwks_url = settings.realm_jwks_map[settings.hospitals_issuer]
        patients_jwks_url = settings.realm_jwks_map[settings.patients_issuer]

        def _transport_handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            self.jwks_requests.append(url)
            if url == hospitals_jwks_url:
                jwks = {"keys": [pair[1] for pair in self._keys["hospitals"].values()]}
                return httpx.Response(200, json=jwks)
            if url == patients_jwks_url:
                jwks = {"keys": [pair[1] for pair in self._keys["patients"].values()]}
                return httpx.Response(200, json=jwks)
            return httpx.Response(404, json={"detail": "JWKS endpoint not found"})

        self._http_client = httpx.Client(transport=httpx.MockTransport(_transport_handler))
        self.verifier = MultiRealmJWKSVerifier(
            realm_jwks_map=settings.realm_jwks_map,
            audience=settings.KEYCLOAK_AUDIENCE,
            max_token_ttl_seconds=settings.MAX_TOKEN_TTL_SECONDS,
            local_oauth_issuer=settings.oauth_issuer,
            local_key_manager=get_oauth_signing_key_manager(settings),
            cache_ttl_seconds=300,
            http_client=self._http_client,
        )

    def rotate_realm_key(self, realm: str, new_kid: str) -> None:
        """Add a rotated RSA signing key to a Keycloak test realm."""
        pem, jwk = _generate_rsa_material(new_kid)
        self._keys[realm][new_kid] = (pem, jwk)
        self.active_kids[realm] = new_kid

    def issue_token(
        self,
        *,
        realm: str = "hospitals",
        roles: list[UserRole | str] | None = None,
        scopes: list[str] | None = None,
        sub: str | None = None,
        hospital_id: UUID | None = None,
        patient_id: UUID | None = None,
        ttl_seconds: int = 900,
        issuer: str | None = None,
        audience: str | None = None,
        kid: str | None = None,
        iat_offset_seconds: int = 0,
    ) -> str:
        """Sign an RS256 JWT mimicking Keycloak's token claims."""
        resolved_kid = kid or self.active_kids[realm]
        private_pem, _ = self._keys[realm][resolved_kid]
        resolved_issuer = issuer or (
            self.settings.hospitals_issuer
            if realm == "hospitals"
            else self.settings.patients_issuer
        )
        now = datetime.now(UTC) + timedelta(seconds=iat_offset_seconds)
        role_values = [
            r.value if isinstance(r, UserRole) else str(r)
            for r in (roles or [UserRole.HOSPITAL_STAFF])
        ]
        payload: dict[str, Any] = {
            "sub": sub or f"kc-{realm}-{uuid4().hex[:8]}",
            "iss": resolved_issuer,
            "aud": audience or self.settings.KEYCLOAK_AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
            "realm_access": {"roles": role_values},
            "scope": " ".join(scopes or []),
        }
        if hospital_id is not None:
            payload["hospital_id"] = str(hospital_id)
        if patient_id is not None:
            payload["patient_id"] = str(patient_id)

        return jwt.encode(
            payload,
            private_pem,
            algorithm="RS256",
            headers={"kid": resolved_kid},
        )

    def make_headers(self, **kwargs: Any) -> dict[str, str]:
        """Build an Authorization Bearer header for test HTTP requests."""
        return {"Authorization": f"Bearer {self.issue_token(**kwargs)}"}


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    """Keep fixed-window rate limiter buckets isolated across tests."""
    get_rate_limiter().reset_in_memory()


@pytest.fixture
def test_settings() -> Settings:
    """Return deterministic Settings instance for test runs."""
    return Settings(
        APP_ENV="test",
        DEBUG=True,
        DATA_RESIDENCY_REGION="ap-south-1",
        AWS_REGION="ap-south-1",
    )


@pytest.fixture
def auth_authority(test_settings: Settings) -> KeycloakTestAuthority:
    """Provide a test Keycloak JWKS & RS256 token authority."""
    return KeycloakTestAuthority(test_settings)


@pytest.fixture
async def db_session(test_settings: Settings) -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated async PostGIS session wrapped in a rolled-back transaction."""
    engine = create_async_engine(test_settings.DATABASE_URL, poolclass=NullPool)
    try:
        connection = await engine.connect()
        transaction = await connection.begin()
        await connection.execute(text("SELECT PostGIS_Version()"))
    except SQLAlchemyError as exc:
        await engine.dispose()
        pytest.fail(f"PostGIS database unavailable for tests: {exc}")
    session_factory = async_sessionmaker(
        bind=connection,
        class_=AsyncSession,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    session = session_factory()
    try:
        yield session
    finally:
        await session.close()
        if transaction.is_active:
            await transaction.rollback()
        await connection.close()
        await engine.dispose()
