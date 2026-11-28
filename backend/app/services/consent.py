"""DPDP Act 2023 consent enforcement and read access-log auditing helpers."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.metrics import CONSENT_DENIED_TOTAL
from app.core.security import AuthenticatedUser, UserRole
from app.models.patient_consent import ConsentStatus, PatientConsent
from app.services.audit import record_audit_event


async def get_active_hospital_consent(
    db: AsyncSession,
    *,
    patient_id: UUID,
    hospital_id: UUID,
) -> PatientConsent | None:
    """Return an active, unexpired, non-revoked consent grant for `(patient_id, hospital_id)`."""
    now = datetime.now(UTC)
    return (
        await db.scalars(
            select(PatientConsent)
            .where(
                PatientConsent.patient_id == patient_id,
                PatientConsent.hospital_id == hospital_id,
                PatientConsent.status == ConsentStatus.GRANTED,
                PatientConsent.revoked_at.is_(None),
                PatientConsent.expires_at > now,
            )
            .order_by(PatientConsent.granted_at.desc())
        )
    ).first()


async def require_valid_consent_for_hospital(
    db: AsyncSession,
    *,
    patient_id: UUID,
    hospital_id: UUID,
    actor_sub: str,
    resource_ref: str,
) -> PatientConsent:
    """Enforce active unexpired consent; audit and raise 403 immediately on miss/expiry/revoke."""
    active = await get_active_hospital_consent(
        db,
        patient_id=patient_id,
        hospital_id=hospital_id,
    )
    if active is not None:
        return active

    latest = (
        await db.scalars(
            select(PatientConsent)
            .where(
                PatientConsent.patient_id == patient_id,
                PatientConsent.hospital_id == hospital_id,
            )
            .order_by(PatientConsent.granted_at.desc())
        )
    ).first()

    now = datetime.now(UTC)
    if latest is None:
        reason = "no_consent_grant"
        detail = "No active DPDP patient consent exists for this hospital."
    elif latest.status == ConsentStatus.REVOKED or latest.revoked_at is not None:
        reason = "consent_revoked"
        detail = "Patient consent for this hospital has been revoked."
    elif latest.status == ConsentStatus.EXPIRED or latest.expires_at <= now:
        reason = "consent_expired"
        detail = "Patient consent for this hospital has expired."
    else:
        reason = "consent_inactive"
        detail = "Patient consent is not currently active."

    await record_audit_event(
        db,
        entity_type="report_access",
        entity_id=latest.id if latest else patient_id,
        event_type="report_access_denied",
        payload={
            "patient_id": str(patient_id),
            "hospital_id": str(hospital_id),
            "actor_sub": actor_sub,
            "reason": reason,
            "resource": resource_ref,
        },
    )
    CONSENT_DENIED_TOTAL.labels(reason=reason).inc()
    await db.commit()
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


async def authorize_patient_record_access(
    db: AsyncSession,
    *,
    user: AuthenticatedUser,
    patient_id: UUID,
    resource_ref: str,
    entity_type: str = "report_access",
    entity_id: UUID | None = None,
    extra_audit_payload: dict[str, Any] | None = None,
) -> PatientConsent | None:
    """Enforce self/consent access for a patient's health data and log an access audit event."""
    if UserRole.PATIENT in user.roles:
        if user.patient_id is not None and user.patient_id != patient_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patients may only access their own health records.",
            )
        await record_audit_event(
            db,
            entity_type=entity_type,
            entity_id=entity_id or patient_id,
            event_type="record_accessed",
            payload={
                "patient_id": str(patient_id),
                "actor_sub": user.sub,
                "actor_type": "patient",
                "resource": resource_ref,
                **(extra_audit_payload or {}),
            },
        )
        await db.commit()
        return None

    if user.hospital_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Hospital or HIS token must carry a 'hospital_id' claim to read patient records."
            ),
        )

    consent = await require_valid_consent_for_hospital(
        db,
        patient_id=patient_id,
        hospital_id=user.hospital_id,
        actor_sub=user.sub,
        resource_ref=resource_ref,
    )

    await record_audit_event(
        db,
        entity_type=entity_type,
        entity_id=entity_id or patient_id,
        event_type="record_accessed",
        payload={
            "patient_id": str(patient_id),
            "hospital_id": str(user.hospital_id),
            "consent_id": str(consent.id),
            "purpose": consent.purpose,
            "actor_sub": user.sub,
            "actor_type": "hospital",
            "resource": resource_ref,
            **(extra_audit_payload or {}),
        },
    )
    await db.commit()
    return consent
