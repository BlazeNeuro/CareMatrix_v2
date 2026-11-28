"""OAuth 2.0 Client Credentials token endpoint and JWKS discovery routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.rate_limit import get_rate_limiter
from app.core.scopes import validate_requested_scopes
from app.core.security import get_oauth_signing_key_manager, verify_client_secret
from app.models.oauth_client import ExternalOAuthClient
from app.schemas.oauth import OAuthTokenResponse
from app.services.audit import record_audit_event

router = APIRouter()


@router.get("/jwks.json")
@router.get("/.well-known/jwks.json")
async def oauth_jwks(
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, list[dict]]:
    """Publish public RS256 JWK for verifying Client Credentials access tokens."""
    key_mgr = get_oauth_signing_key_manager(settings)
    return {"keys": [key_mgr.public_jwk]}


@router.get("/.well-known/openid-configuration")
async def oauth_metadata(
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, object]:
    """Return OAuth 2.0 / SMART on FHIR server metadata for external HIS integrations."""
    issuer = settings.oauth_issuer
    return {
        "issuer": issuer,
        "token_endpoint": f"{issuer}/token",
        "jwks_uri": f"{issuer}/jwks.json",
        "grant_types_supported": ["client_credentials"],
        "token_endpoint_auth_methods_supported": ["client_secret_post"],
        "scopes_supported": [
            "hospital/Request.read",
            "hospital/Request.write",
            "patient/Observation.read",
            "patient/DiagnosticReport.read",
            "patient/DiagnosticReport.write",
            "system/*.read",
            "system/*.write",
        ],
    }


@router.post("/token", response_model=OAuthTokenResponse)
async def issue_client_credentials_token(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    grant_type: Annotated[str, Form()],
    client_id: Annotated[str, Form()],
    client_secret: Annotated[str, Form()],
    scope: Annotated[str | None, Form()] = None,
) -> OAuthTokenResponse:
    """Issue a short-lived RS256 access token for external HIS/EMR Client Credentials."""
    client_ip = request.client.host if request.client else "unknown"
    limiter = get_rate_limiter()
    try:
        await limiter.check_limit(
            key=f"token:{client_id}:{client_ip}",
            limit_per_minute=settings.RATE_LIMIT_TOKEN_PER_MINUTE,
            redis_url=settings.REDIS_URL if settings.APP_ENV != "test" else None,
        )
    except HTTPException:
        await record_audit_event(
            db,
            entity_type="auth",
            entity_id=UUID(int=0),
            event_type="auth_rate_limited",
            payload={"client_id": client_id, "ip": client_ip, "endpoint": "/oauth/token"},
        )
        await db.commit()
        raise

    if grant_type != "client_credentials":
        await record_audit_event(
            db,
            entity_type="auth",
            entity_id=UUID(int=0),
            event_type="auth_token_denied",
            payload={"client_id": client_id, "reason": "unsupported_grant_type"},
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported grant_type. Only 'client_credentials' is supported.",
        )

    client_row = (
        await db.scalars(
            select(ExternalOAuthClient).where(ExternalOAuthClient.client_id == client_id)
        )
    ).one_or_none()

    if (
        client_row is None
        or not client_row.is_active
        or not verify_client_secret(client_secret, client_row.secret_hash)
    ):
        await record_audit_event(
            db,
            entity_type="auth",
            entity_id=client_row.id if client_row else UUID(int=0),
            event_type="auth_token_denied",
            payload={"client_id": client_id, "reason": "invalid_or_revoked_client"},
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked client credentials.",
            headers={"WWW-Authenticate": "Basic"},
        )

    if scope and scope.strip():
        requested_scopes = [s.strip() for s in scope.split() if s.strip()]
        try:
            validated_scopes = validate_requested_scopes(requested_scopes)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        disallowed = [s for s in validated_scopes if s not in client_row.allowed_scopes]
        if disallowed:
            await record_audit_event(
                db,
                entity_type="auth",
                entity_id=client_row.id,
                event_type="auth_token_denied",
                payload={
                    "client_id": client_id,
                    "reason": "scope_exceeds_registered",
                    "disallowed": disallowed,
                },
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Requested scope(s) not authorized for this client: {disallowed}",
            )
        granted_scopes = validated_scopes
    else:
        granted_scopes = list(client_row.allowed_scopes)

    ttl = min(settings.ACCESS_TOKEN_TTL_SECONDS, settings.MAX_TOKEN_TTL_SECONDS)
    key_mgr = get_oauth_signing_key_manager(settings)
    token = key_mgr.issue_client_credentials_token(
        issuer=settings.oauth_issuer,
        audience=settings.KEYCLOAK_AUDIENCE,
        client_id=client_row.client_id,
        hospital_id=client_row.hospital_id,
        scopes=granted_scopes,
        ttl_seconds=ttl,
    )

    await record_audit_event(
        db,
        entity_type="auth",
        entity_id=client_row.id,
        event_type="auth_token_issued",
        payload={
            "client_id": client_row.client_id,
            "hospital_id": str(client_row.hospital_id),
            "scopes": granted_scopes,
            "expires_in": ttl,
        },
    )
    await db.commit()

    return OAuthTokenResponse(
        access_token=token,
        token_type="Bearer",
        expires_in=ttl,
        scope=" ".join(granted_scopes),
    )
