"""Developer onboarding endpoints for hospital admins to manage external HIS clients."""

import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import (
    AuthenticatedUser,
    UserRole,
    hash_client_secret,
    require_access,
)
from app.models.hospital import Hospital
from app.models.oauth_client import ExternalOAuthClient
from app.schemas.oauth import (
    ClientSecretOut,
    ClientSummaryOut,
    RegisterClientPayload,
)
from app.services.audit import record_audit_event

router = APIRouter()


def _generate_client_credentials() -> tuple[str, str]:
    """Generate a prefixed OAuth2 client_id and high-entropy client_secret."""
    client_id = f"ml_his_{secrets.token_hex(8)}"
    client_secret = f"ml_sec_{secrets.token_urlsafe(32)}"
    return client_id, client_secret


@router.post("/clients", response_model=ClientSecretOut, status_code=201)
async def register_external_client(
    payload: RegisterClientPayload,
    user: Annotated[
        AuthenticatedUser,
        Depends(require_access(roles=(UserRole.HOSPITAL_ADMIN,))),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ClientSecretOut:
    """Register an external HIS/EMR client for the admin's hospital and return secret once."""
    if user.hospital_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital admin token missing 'hospital_id' claim.",
        )

    hospital = await db.get(Hospital, user.hospital_id)
    if hospital is None or not hospital.verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital not found or not verified.",
        )

    client_id, raw_secret = _generate_client_credentials()
    client = ExternalOAuthClient(
        hospital_id=user.hospital_id,
        app_name=payload.app_name,
        client_id=client_id,
        secret_hash=hash_client_secret(raw_secret),
        secret_prefix=raw_secret[:14],
        allowed_scopes=payload.allowed_scopes,
        is_active=True,
        secret_version=1,
        created_by_sub=user.sub,
    )
    db.add(client)
    await db.flush()

    await record_audit_event(
        db,
        entity_type="auth",
        entity_id=client.id,
        event_type="auth_client_registered",
        payload={
            "hospital_id": str(user.hospital_id),
            "client_id": client_id,
            "app_name": payload.app_name,
            "allowed_scopes": payload.allowed_scopes,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(client)

    return ClientSecretOut(
        **ClientSummaryOut.model_validate(client).model_dump(),
        client_secret=raw_secret,
    )


@router.get("/clients", response_model=list[ClientSummaryOut])
async def list_external_clients(
    user: Annotated[
        AuthenticatedUser,
        Depends(require_access(roles=(UserRole.HOSPITAL_ADMIN,))),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ClientSummaryOut]:
    """List external OAuth2 clients registered for the admin's hospital."""
    if user.hospital_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital admin token missing 'hospital_id' claim.",
        )

    rows = (
        await db.scalars(
            select(ExternalOAuthClient)
            .where(ExternalOAuthClient.hospital_id == user.hospital_id)
            .order_by(ExternalOAuthClient.created_at.desc())
        )
    ).all()
    return [ClientSummaryOut.model_validate(row) for row in rows]


@router.post("/clients/{client_id}/rotate", response_model=ClientSecretOut)
async def rotate_client_secret(
    client_id: str,
    user: Annotated[
        AuthenticatedUser,
        Depends(require_access(roles=(UserRole.HOSPITAL_ADMIN,))),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ClientSecretOut:
    """Rotate the client_secret for an active external OAuth2 client."""
    if user.hospital_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital admin token missing 'hospital_id' claim.",
        )

    client = (
        await db.scalars(
            select(ExternalOAuthClient).where(
                ExternalOAuthClient.client_id == client_id,
                ExternalOAuthClient.hospital_id == user.hospital_id,
            )
        )
    ).one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="External OAuth client not found.")
    if not client.is_active:
        raise HTTPException(status_code=409, detail="Cannot rotate a revoked client.")

    new_secret = f"ml_sec_{secrets.token_urlsafe(32)}"
    client.secret_hash = hash_client_secret(new_secret)
    client.secret_prefix = new_secret[:14]
    client.secret_version += 1
    client.rotated_at = datetime.now(UTC)

    await record_audit_event(
        db,
        entity_type="auth",
        entity_id=client.id,
        event_type="auth_secret_rotated",
        payload={
            "hospital_id": str(user.hospital_id),
            "client_id": client_id,
            "secret_version": client.secret_version,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(client)

    return ClientSecretOut(
        **ClientSummaryOut.model_validate(client).model_dump(),
        client_secret=new_secret,
    )


@router.delete("/clients/{client_id}", response_model=ClientSummaryOut)
async def revoke_external_client(
    client_id: str,
    user: Annotated[
        AuthenticatedUser,
        Depends(require_access(roles=(UserRole.HOSPITAL_ADMIN,))),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ClientSummaryOut:
    """Revoke an external OAuth2 client so it can no longer obtain access tokens."""
    if user.hospital_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital admin token missing 'hospital_id' claim.",
        )

    client = (
        await db.scalars(
            select(ExternalOAuthClient).where(
                ExternalOAuthClient.client_id == client_id,
                ExternalOAuthClient.hospital_id == user.hospital_id,
            )
        )
    ).one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="External OAuth client not found.")

    if client.is_active:
        client.is_active = False
        client.revoked_at = datetime.now(UTC)
        await record_audit_event(
            db,
            entity_type="auth",
            entity_id=client.id,
            event_type="auth_client_revoked",
            payload={
                "hospital_id": str(user.hospital_id),
                "client_id": client_id,
                "actor_sub": user.sub,
            },
        )
        await db.commit()
        await db.refresh(client)

    return ClientSummaryOut.model_validate(client)
