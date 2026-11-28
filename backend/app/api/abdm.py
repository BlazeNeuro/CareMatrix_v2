"""ABDM Sandbox / Gateway REST endpoints for ABHA verification & Consent Manager."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import AuthenticatedUser, UserRole, require_access
from app.models.hospital import Hospital
from app.models.patient import Patient
from app.models.patient_consent import ConsentStatus, PatientConsent
from app.services.abdm import ABDMAdapter, AbdmIntegrationError, get_abdm_adapter
from app.services.audit import record_audit_event

router = APIRouter()


class VerifyAbhaPayload(BaseModel):
    """Payload to verify a patient's ABHA number or ABHA address via ABDM."""

    abha_id: str = Field(min_length=5, max_length=64)
    otp: str | None = Field(default=None, min_length=4, max_length=8)
    patient_id: UUID | None = None


class VerifyAbhaOut(BaseModel):
    """Verified ABHA response linked optionally to a MediLink patient."""

    verified: bool
    abha_id: str
    abha_address: str
    kyc_status: str
    sandbox_txn_id: str
    provider: str
    patient_id: UUID | None = None


class AbdmConsentRequestPayload(BaseModel):
    """Hospital request to initiate an ABDM Consent Manager artefact."""

    patient_id: UUID
    hospital_id: UUID
    abha_id: str = Field(min_length=5, max_length=64)
    purpose: str = Field(default="CAREMGT", min_length=2, max_length=64)
    hi_types: list[str] = Field(
        default_factory=lambda: ["DiagnosticReport", "Observation", "DocumentReference"]
    )
    expires_in_hours: int = Field(default=72, ge=1, le=8760)


class AbdmConsentRequestOut(BaseModel):
    """ABDM Consent Manager artefact request status."""

    consent_request_id: str
    status: str
    cm_id: str
    abha_id: str
    purpose: str
    hi_types: list[str]
    expires_at: datetime
    provider: str


class AbdmConsentDecisionPayload(BaseModel):
    """Patient or ABDM Consent Manager artefact approval/revocation decision."""

    consent_request_id: str
    patient_id: UUID
    hospital_id: UUID
    decision: Literal["GRANTED", "DENIED", "REVOKED"]
    purpose: str = Field(default="CAREMGT", min_length=2, max_length=64)
    hi_types: list[str] = Field(
        default_factory=lambda: ["DiagnosticReport", "Observation", "DocumentReference"]
    )
    expires_in_hours: int = Field(default=72, ge=1, le=8760)


class AbdmConsentDecisionOut(BaseModel):
    """Result after processing an ABDM Consent Manager grant/revoke decision."""

    consent_request_id: str
    decision: str
    consent_id: UUID | None = None
    status: str


@router.post("/abha/verify", response_model=VerifyAbhaOut)
async def verify_abha_endpoint(
    payload: VerifyAbhaPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    abdm: Annotated[ABDMAdapter, Depends(get_abdm_adapter)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.PATIENT,
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.PATIENT_PATIENT_WRITE.value,
                    SmartScope.PATIENT_PATIENT_READ.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> VerifyAbhaOut:
    """Verify an ABHA ID via configured ABDMAdapter and link to Patient record."""
    if UserRole.PATIENT in user.roles and payload.patient_id is not None:
        if user.patient_id is not None and user.patient_id != payload.patient_id:
            raise HTTPException(status_code=403, detail="Cannot verify ABHA for another patient.")

    try:
        res = await abdm.verify_abha_id(abha_id=payload.abha_id, otp=payload.otp)
    except AbdmIntegrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    linked_patient_id = payload.patient_id or user.patient_id
    if linked_patient_id is not None:
        patient = await db.get(Patient, linked_patient_id)
        if patient is None:
            raise HTTPException(status_code=404, detail="Patient not found.")
        patient.abha_id = res.abha_id
        patient.abdm_verified = True
        await record_audit_event(
            db,
            entity_type="abdm",
            entity_id=patient.id,
            event_type="abdm_abha_verified",
            payload={
                "patient_id": str(patient.id),
                "abha_hash": hashlib.sha256(res.abha_id.encode("utf-8")).hexdigest(),
                "provider": res.provider,
                "actor_sub": user.sub,
            },
        )
        await db.commit()

    return VerifyAbhaOut(
        verified=res.verified,
        abha_id=res.abha_id,
        abha_address=res.abha_address,
        kyc_status=res.kyc_status,
        sandbox_txn_id=res.sandbox_txn_id,
        provider=res.provider,
        patient_id=linked_patient_id,
    )


@router.post("/consent/request", response_model=AbdmConsentRequestOut, status_code=201)
async def initiate_abdm_consent(
    payload: AbdmConsentRequestPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    abdm: Annotated[ABDMAdapter, Depends(get_abdm_adapter)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.PATIENT_CONSENT_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> AbdmConsentRequestOut:
    """Initiate an HIU consent artefact request through the ABDM Consent Manager."""
    if user.hospital_id is not None and user.hospital_id != payload.hospital_id:
        raise HTTPException(status_code=403, detail="Token hospital_id mismatch.")

    patient = await db.get(Patient, payload.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")
    hospital = await db.get(Hospital, payload.hospital_id)
    if hospital is None or not hospital.verified:
        raise HTTPException(status_code=404, detail="Verified hospital not found.")

    expires_at = datetime.now(UTC) + timedelta(hours=payload.expires_in_hours)
    try:
        res = await abdm.initiate_consent_request(
            abha_id=payload.abha_id,
            hospital_id=hospital.id,
            hospital_name=hospital.name,
            purpose=payload.purpose,
            hi_types=payload.hi_types,
            expires_at=expires_at,
        )
    except AbdmIntegrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    await record_audit_event(
        db,
        entity_type="abdm",
        entity_id=hospital.id,
        event_type="abdm_consent_requested",
        payload={
            "consent_request_id": res.consent_request_id,
            "hospital_id": str(hospital.id),
            "patient_id": str(patient.id),
            "purpose": res.purpose,
            "provider": res.provider,
            "actor_sub": user.sub,
        },
    )
    await db.commit()

    return AbdmConsentRequestOut(
        consent_request_id=res.consent_request_id,
        status=res.status,
        cm_id=res.cm_id,
        abha_id=res.abha_id,
        purpose=res.purpose,
        hi_types=res.hi_types,
        expires_at=res.expires_at,
        provider=res.provider,
    )


@router.post("/consent/decision", response_model=AbdmConsentDecisionOut)
async def process_abdm_consent_decision(
    payload: AbdmConsentDecisionPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT, UserRole.HOSPITAL_ADMIN),
                scopes=(
                    SmartScope.PATIENT_CONSENT_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> AbdmConsentDecisionOut:
    """Process ABDM Consent Manager patient approval or revocation notification."""
    if UserRole.PATIENT in user.roles and user.patient_id is not None:
        if user.patient_id != payload.patient_id:
            raise HTTPException(status_code=403, detail="Cannot decide another patient's consent.")

    now = datetime.now(UTC)
    if payload.decision == "GRANTED":
        consent = PatientConsent(
            patient_id=payload.patient_id,
            hospital_id=payload.hospital_id,
            purpose=f"abdm:{payload.purpose}",
            scope=f"abdm:{','.join(payload.hi_types)}",
            status=ConsentStatus.GRANTED,
            granted_at=now,
            expires_at=now + timedelta(hours=payload.expires_in_hours),
        )
        db.add(consent)
        await db.flush()
        await record_audit_event(
            db,
            entity_type="consent",
            entity_id=consent.id,
            event_type="consent_granted",
            payload={
                "patient_id": str(payload.patient_id),
                "hospital_id": str(payload.hospital_id),
                "abdm_consent_request_id": payload.consent_request_id,
                "purpose": consent.purpose,
            },
        )
        await db.commit()
        return AbdmConsentDecisionOut(
            consent_request_id=payload.consent_request_id,
            decision=payload.decision,
            consent_id=consent.id,
            status="granted",
        )

    active_grants = (
        await db.scalars(
            select(PatientConsent).where(
                PatientConsent.patient_id == payload.patient_id,
                PatientConsent.hospital_id == payload.hospital_id,
                PatientConsent.status == ConsentStatus.GRANTED,
            )
        )
    ).all()
    for grant in active_grants:
        grant.status = ConsentStatus.REVOKED
        grant.revoked_at = now
        await record_audit_event(
            db,
            entity_type="consent",
            entity_id=grant.id,
            event_type="consent_revoked",
            payload={
                "patient_id": str(payload.patient_id),
                "hospital_id": str(payload.hospital_id),
                "abdm_consent_request_id": payload.consent_request_id,
            },
        )
    await db.commit()
    return AbdmConsentDecisionOut(
        consent_request_id=payload.consent_request_id,
        decision=payload.decision,
        consent_id=active_grants[0].id if active_grants else None,
        status=payload.decision.lower(),
    )
