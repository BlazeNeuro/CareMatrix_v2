"""Multi-realm Keycloak JWKS verifier, local RS256 token signer, RBAC, and SMART scopes."""

import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from threading import Lock
from typing import Annotated, Any
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from jwt.algorithms import RSAAlgorithm
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.rate_limit import get_rate_limiter
from app.core.scopes import has_any_required_scope
from app.services.audit import record_audit_event

_bearer_scheme = HTTPBearer(auto_error=False)


class UserRole(StrEnum):
    """Canonical roles across Keycloak 'hospitals' and 'patients' realms."""

    HOSPITAL_ADMIN = "hospital_admin"
    HOSPITAL_STAFF = "hospital_staff"
    PATIENT = "patient"
    EXTERNAL_HIS = "external_his"


class AuthenticatedUser(BaseModel):
    """Verified caller identity, roles, and SMART on FHIR scopes."""

    sub: str
    realm: str
    roles: set[UserRole] = Field(default_factory=set)
    scopes: set[str] = Field(default_factory=set)
    hospital_id: UUID | None = None
    patient_id: UUID | None = None
    client_id: str | None = None
    username: str | None = None
    email: str | None = None
    token_claims: dict[str, Any] = Field(default_factory=dict)


def hash_client_secret(secret: str) -> str:
    """Hash an OAuth2 client secret using PBKDF2-HMAC-SHA256 with random salt."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        salt.encode("utf-8"),
        120_000,
    ).hex()
    return f"{salt}${digest}"


def verify_client_secret(secret: str, stored_hash: str) -> bool:
    """Verify a plaintext OAuth2 client secret in constant time."""
    if "$" not in stored_hash:
        return False
    salt, expected_digest = stored_hash.split("$", 1)
    candidate_digest = hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        salt.encode("utf-8"),
        120_000,
    ).hex()
    return hmac.compare_digest(candidate_digest, expected_digest)


class OAuthSigningKeyManager:
    """Holds RS256 keypair used to sign and verify Client Credentials tokens."""

    def __init__(self, private_pem: str | None = None, kid: str = "medilink-oauth-1") -> None:
        self.kid = kid
        if private_pem:
            normalized_pem = private_pem.replace("\\n", "\n").strip()
            private_key = serialization.load_pem_private_key(
                normalized_pem.encode("utf-8"),
                password=None,
            )
            self._private_pem = normalized_pem.encode("utf-8")
        else:
            private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            self._private_pem = private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        self.public_key = private_key.public_key()
        self.public_jwk = json.loads(RSAAlgorithm.to_jwk(self.public_key))
        self.public_jwk["kid"] = self.kid
        self.public_jwk["use"] = "sig"
        self.public_jwk["alg"] = "RS256"

    def _sign_jwt(
        self,
        *,
        issuer: str,
        audience: str,
        sub: str,
        realm: str,
        roles: list[str],
        scopes: list[str],
        ttl_seconds: int,
        extra_claims: dict[str, Any] | None = None,
    ) -> str:
        """Sign a short-lived RS256 access token."""
        now = datetime.now(UTC)
        payload: dict[str, Any] = {
            "sub": sub,
            "iss": issuer,
            "aud": audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
            "realm": realm,
            "realm_access": {"roles": roles},
            "scope": " ".join(scopes),
        }
        if extra_claims:
            payload.update(extra_claims)
        return jwt.encode(
            payload,
            self._private_pem,
            algorithm="RS256",
            headers={"kid": self.kid},
        )

    def issue_client_credentials_token(
        self,
        *,
        issuer: str,
        audience: str,
        client_id: str,
        hospital_id: UUID,
        scopes: list[str],
        ttl_seconds: int,
    ) -> str:
        """Sign a short-lived RS256 access token for an external HIS/EMR client."""
        return self._sign_jwt(
            issuer=issuer,
            audience=audience,
            sub=f"client:{client_id}",
            realm="hospitals",
            roles=[UserRole.EXTERNAL_HIS.value, UserRole.HOSPITAL_STAFF.value],
            scopes=scopes,
            ttl_seconds=ttl_seconds,
            extra_claims={
                "hospital_id": str(hospital_id),
                "azp": client_id,
                "client_id": client_id,
            },
        )

    def issue_hospital_staff_token(
        self,
        *,
        issuer: str,
        audience: str,
        sub: str,
        email: str,
        hospital_id: UUID,
        roles: list[str],
        scopes: list[str],
        ttl_seconds: int,
    ) -> str:
        """Sign a short-lived RS256 access token for registered hospital staff."""
        return self._sign_jwt(
            issuer=issuer,
            audience=audience,
            sub=sub,
            realm="hospitals",
            roles=roles,
            scopes=scopes,
            ttl_seconds=ttl_seconds,
            extra_claims={
                "hospital_id": str(hospital_id),
                "email": email,
                "preferred_username": email,
            },
        )

    def issue_patient_token(
        self,
        *,
        issuer: str,
        audience: str,
        sub: str,
        patient_id: UUID,
        name: str,
        scopes: list[str],
        ttl_seconds: int,
    ) -> str:
        """Sign a short-lived RS256 access token for local dev patient sessions."""
        return self._sign_jwt(
            issuer=issuer,
            audience=audience,
            sub=sub,
            realm="patients",
            roles=[UserRole.PATIENT.value],
            scopes=scopes,
            ttl_seconds=ttl_seconds,
            extra_claims={
                "patient_id": str(patient_id),
                "name": name,
            },
        )


_DEV_OAUTH_KEY_PATH = Path(__file__).resolve().parents[2] / ".oauth-dev-key.pem"
_signing_key_manager: OAuthSigningKeyManager | None = None
_signing_key_lock = Lock()


def get_oauth_signing_key_manager(settings: Settings | None = None) -> OAuthSigningKeyManager:
    """Return singleton RS256 OAuth signing key manager (persisted in local dev)."""
    global _signing_key_manager
    resolved = settings or get_settings()
    with _signing_key_lock:
        if _signing_key_manager is None:
            private_pem = resolved.OAUTH_RSA_PRIVATE_KEY_PEM
            if not private_pem and resolved.APP_ENV == "development":
                if _DEV_OAUTH_KEY_PATH.exists():
                    private_pem = _DEV_OAUTH_KEY_PATH.read_text(encoding="utf-8")
                    _signing_key_manager = OAuthSigningKeyManager(private_pem=private_pem)
                else:
                    mgr = OAuthSigningKeyManager()
                    _DEV_OAUTH_KEY_PATH.write_bytes(mgr._private_pem)
                    _DEV_OAUTH_KEY_PATH.chmod(0o600)
                    _signing_key_manager = mgr
            else:
                _signing_key_manager = OAuthSigningKeyManager(private_pem=private_pem)
        return _signing_key_manager


class MultiRealmJWKSVerifier:
    """Verifies RS256 JWTs across Keycloak 'hospitals'/'patients' realms and local /oauth."""

    def __init__(
        self,
        *,
        realm_jwks_map: dict[str, str],
        audience: str,
        max_token_ttl_seconds: int,
        local_oauth_issuer: str,
        local_key_manager: OAuthSigningKeyManager,
        cache_ttl_seconds: int = 300,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._realm_jwks_map = realm_jwks_map
        self._audience = audience
        self._max_token_ttl_seconds = max_token_ttl_seconds
        self._local_oauth_issuer = local_oauth_issuer
        self._local_key_manager = local_key_manager
        self._cache_ttl_seconds = cache_ttl_seconds
        self._http_client = http_client
        self._keys_by_issuer: dict[str, dict[str, Any]] = {}
        self._expires_at_by_issuer: dict[str, float] = {}
        self._lock = Lock()

    def _fetch_jwks(self, jwks_url: str) -> dict[str, Any]:
        """Download JWKS JSON from Keycloak and index RSA keys by kid."""
        if self._http_client is not None:
            response = self._http_client.get(jwks_url, timeout=5.0)
        else:
            with httpx.Client(timeout=5.0) as client:
                response = client.get(jwks_url)
        response.raise_for_status()
        payload = response.json()
        keys: dict[str, Any] = {}
        for jwk in payload.get("keys", []):
            kid = jwk.get("kid")
            if kid and jwk.get("kty") == "RSA":
                keys[kid] = RSAAlgorithm.from_jwk(jwk)
        return keys

    def _resolve_signing_key(self, issuer: str, kid: str) -> Any:
        """Resolve RSA public key for `(issuer, kid)` from local signer or JWKS cache."""
        if issuer == self._local_oauth_issuer:
            if kid == self._local_key_manager.kid:
                return self._local_key_manager.public_key
            return None

        jwks_url = self._realm_jwks_map.get(issuer)
        if not jwks_url:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Untrusted token issuer '{issuer}'.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        now = time.monotonic()
        with self._lock:
            cached = self._keys_by_issuer.get(issuer, {})
            expires_at = self._expires_at_by_issuer.get(issuer, 0.0)
            if now >= expires_at or kid not in cached:
                cached = self._fetch_jwks(jwks_url)
                self._keys_by_issuer[issuer] = cached
                self._expires_at_by_issuer[issuer] = time.monotonic() + self._cache_ttl_seconds
            return cached.get(kid)

    def decode_token(self, token: str) -> dict[str, Any]:
        """Validate JWT header, signature, issuer, audience, and token expiry bounds."""
        try:
            header = jwt.get_unverified_header(token)
            unverified_claims = jwt.decode(
                token,
                options={"verify_signature": False},
            )
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Malformed bearer JWT.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        kid = header.get("kid")
        issuer = unverified_claims.get("iss")
        if not kid or not issuer:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token missing required 'kid' header or 'iss' claim.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            signing_key = self._resolve_signing_key(str(issuer), str(kid))
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to reach Keycloak JWKS endpoint.",
            ) from exc

        if signing_key is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unknown token signing key.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            claims = jwt.decode(
                token,
                key=signing_key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=str(issuer),
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        ttl = int(claims["exp"]) - int(claims["iat"])
        if ttl <= 0 or ttl > self._max_token_ttl_seconds:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    f"Token lifetime ({ttl}s) violates max allowed TTL "
                    f"({self._max_token_ttl_seconds}s)."
                ),
                headers={"WWW-Authenticate": "Bearer"},
            )

        return claims


_verifiers: dict[tuple[str, str, str, int], MultiRealmJWKSVerifier] = {}
_verifiers_lock = Lock()


def get_jwt_verifier(
    settings: Annotated[Settings, Depends(get_settings)],
) -> MultiRealmJWKSVerifier:
    """Return cached MultiRealmJWKSVerifier configured for hospitals and patients realms."""
    key = (
        settings.hospitals_issuer,
        settings.patients_issuer,
        settings.oauth_issuer,
        settings.MAX_TOKEN_TTL_SECONDS,
    )
    with _verifiers_lock:
        verifier = _verifiers.get(key)
        if verifier is None:
            verifier = MultiRealmJWKSVerifier(
                realm_jwks_map=settings.realm_jwks_map,
                audience=settings.KEYCLOAK_AUDIENCE,
                max_token_ttl_seconds=settings.MAX_TOKEN_TTL_SECONDS,
                local_oauth_issuer=settings.oauth_issuer,
                local_key_manager=get_oauth_signing_key_manager(settings),
                cache_ttl_seconds=settings.KEYCLOAK_JWKS_CACHE_TTL_SECONDS,
            )
            _verifiers[key] = verifier
        return verifier


def _parse_optional_uuid(raw_value: Any, claim_name: str) -> UUID | None:
    """Parse optional UUID claim from token."""
    if raw_value is None or raw_value == "":
        return None
    try:
        return UUID(str(raw_value))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid UUID in token claim '{claim_name}'.",
        ) from exc


def extract_user_from_claims(
    claims: dict[str, Any],
    settings: Settings,
) -> AuthenticatedUser:
    """Convert validated JWT claims into an AuthenticatedUser."""
    issuer = str(claims.get("iss", ""))
    if issuer == settings.patients_issuer:
        realm = "patients"
    elif issuer == settings.oauth_issuer and claims.get("realm") == "patients":
        realm = "patients"
    elif issuer == settings.hospitals_issuer or issuer == settings.oauth_issuer:
        realm = "hospitals"
    else:
        realm = str(claims.get("realm") or "unknown")

    raw_roles = claims.get("realm_access", {}).get("roles", [])
    roles: set[UserRole] = set()
    for role_name in raw_roles:
        try:
            roles.add(UserRole(role_name))
        except ValueError:
            continue

    raw_scope = claims.get("scope", "")
    if isinstance(raw_scope, str):
        scopes = {s.strip() for s in raw_scope.split() if s.strip()}
    elif isinstance(raw_scope, list):
        scopes = {str(s).strip() for s in raw_scope if str(s).strip()}
    else:
        scopes = set()

    scp_claim = claims.get("scp")
    if isinstance(scp_claim, list):
        scopes.update(str(s).strip() for s in scp_claim if str(s).strip())

    return AuthenticatedUser(
        sub=str(claims["sub"]),
        realm=realm,
        roles=roles,
        scopes=scopes,
        hospital_id=_parse_optional_uuid(claims.get("hospital_id"), "hospital_id"),
        patient_id=_parse_optional_uuid(claims.get("patient_id"), "patient_id"),
        client_id=claims.get("client_id") or claims.get("azp"),
        username=claims.get("preferred_username"),
        email=claims.get("email"),
        token_claims=claims,
    )


async def _log_auth_event(
    db: AsyncSession,
    *,
    event_type: str,
    entity_id: UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Persist an auth audit event without masking the caller's HTTP error."""
    from uuid import uuid4

    try:
        await record_audit_event(
            db,
            entity_type="auth",
            entity_id=entity_id or uuid4(),
            event_type=event_type,
            payload=payload or {},
        )
        await db.commit()
    except Exception:
        await db.rollback()


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    verifier: Annotated[MultiRealmJWKSVerifier, Depends(get_jwt_verifier)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AuthenticatedUser:
    """Authenticate request via Bearer JWT, enforce API rate limit, and audit failures."""
    client_ip = request.client.host if request.client else "unknown"
    if credentials is None or credentials.scheme.lower() != "bearer":
        await _log_auth_event(
            db,
            event_type="auth_jwt_rejected",
            payload={"reason": "missing_bearer", "path": request.url.path, "ip": client_ip},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = verifier.decode_token(credentials.credentials)
        user = extract_user_from_claims(claims, settings)
    except HTTPException as exc:
        await _log_auth_event(
            db,
            event_type="auth_jwt_rejected",
            payload={
                "reason": exc.detail,
                "path": request.url.path,
                "ip": client_ip,
            },
        )
        raise

    limiter = get_rate_limiter()
    try:
        await limiter.check_limit(
            key=f"api:{user.sub}",
            limit_per_minute=settings.RATE_LIMIT_API_PER_MINUTE,
            redis_url=settings.REDIS_URL if settings.APP_ENV != "test" else None,
        )
    except HTTPException:
        await _log_auth_event(
            db,
            event_type="auth_rate_limited",
            payload={"sub": user.sub, "path": request.url.path, "ip": client_ip},
        )
        raise

    return user


def require_access(
    *,
    roles: tuple[UserRole, ...],
    scopes: tuple[str, ...] = (),
) -> Callable[..., AuthenticatedUser]:
    """Build a FastAPI dependency enforcing RBAC roles and SMART on FHIR scopes."""
    allowed_roles = frozenset(roles)

    async def _enforce(
        request: Request,
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> AuthenticatedUser:
        if not user.roles.intersection(allowed_roles):
            await _log_auth_event(
                db,
                event_type="auth_access_denied",
                payload={
                    "sub": user.sub,
                    "reason": "insufficient_role",
                    "roles": sorted(r.value for r in user.roles),
                    "path": request.url.path,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions for this resource.",
            )

        if scopes and not has_any_required_scope(user.scopes, scopes):
            await _log_auth_event(
                db,
                event_type="auth_access_denied",
                payload={
                    "sub": user.sub,
                    "reason": "insufficient_smart_scope",
                    "granted_scopes": sorted(user.scopes),
                    "required_scopes": list(scopes),
                    "path": request.url.path,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required SMART on FHIR scope. Need one of: {list(scopes)}",
            )

        return user

    return _enforce
