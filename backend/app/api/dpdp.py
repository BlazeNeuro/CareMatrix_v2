"""DPDP Act 2023 rights endpoints: data export, correction, erasure, consent history."""

from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import AuthenticatedUser, UserRole, require_access
from app.models.audit_event import AuditEvent
from app.models.fhir_resource import FhirResource
from app.models.hospital import Hospital
from app.models.patient import Patient
from app.models.patient_consent import ConsentStatus, PatientConsent, PatientRequestChoice
from app.models.patient_report import PatientReport
from app.services.audit import record_audit_event
from app.services.crypto_storage import (
    EncryptedReportStorageService,
    get_report_storage_service,
)

router = APIRouter()


class DpdpCorrectionPayload(BaseModel):
    """Patient request to correct inaccurate identity fields (DPDP Sec 12)."""

    patient_id: UUID
    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, min_length=8, max_length=32)
    abha_id: str | None = Field(default=None, max_length=64)
    reason: str = Field(min_length=2, max_length=255)


class DpdpCorrectionOut(BaseModel):
    """Confirmation of applied DPDP data correction."""

    patient_id: UUID
    name: str
    phone: str
    abha_id: str | None
    updated_fhir_patient_records: int
    audit_event_id: UUID


class DpdpErasurePayload(BaseModel):
    """Patient request for right to erasure (off-chain deleted, chain keeps hashes)."""

    patient_id: UUID
    reason: str = Field(default="patient_withdrawal_and_erasure", min_length=2, max_length=255)


class DpdpErasureOut(BaseModel):
    """Summary of off-chain data erased while preserving non-PII on-chain hashes."""

    patient_id: UUID
    erased_at: datetime
    deleted_s3_objects: int
    deleted_report_rows: int
    deleted_fhir_resources: int
    revoked_consents: int
    chain_hashes_preserved: bool = True


class ConsentHistoryEntry(BaseModel):
    """Consent grant/revocation history item for patient transparency."""

    id: UUID
    hospital_id: UUID
    hospital_name: str
    purpose: str
    scope: str
    status: str
    granted_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    chain_tx_hash: str | None = None


class AccessAuditEntry(BaseModel):
    """Non-PHI record of hospital/patient access events on the patient's data."""

    audit_event_id: UUID
    entity_type: str
    event_type: str
    actor_sub: str | None = None
    hospital_id: str | None = None
    purpose: str | None = None
    chain_tx_hash: str | None = None
    created_at: datetime


class DpdpConsentHistoryOut(BaseModel):
    """Combined DPDP consent history and access log view."""

    patient_id: UUID
    consents: list[ConsentHistoryEntry]
    access_logs: list[AccessAuditEntry]


def _assert_self_patient(user: AuthenticatedUser, patient_id: UUID) -> None:
    if user.patient_id is not None and user.patient_id != patient_id:
        raise HTTPException(
            status_code=403,
            detail="Patients may only perform DPDP rights actions on their own records.",
        )


@router.get("/export")
async def export_patient_data(
    patient_id: Annotated[UUID, Query()],
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(
                    SmartScope.PATIENT_PATIENT_READ.value,
                    SmartScope.PATIENT_CONSENT_READ.value,
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                ),
            )
        ),
    ],
) -> dict[str, Any]:
    """Export all off-chain personal & health metadata owned by the patient (DPDP Sec 11)."""
    _assert_self_patient(user, patient_id)
    patient = await db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    consents = (
        await db.scalars(
            select(PatientConsent).where(PatientConsent.patient_id == patient_id)
        )
    ).all()
    reports = (
        await db.scalars(
            select(PatientReport).where(PatientReport.patient_id == patient_id)
        )
    ).all()
    fhir_rows = (
        await db.scalars(
            select(FhirResource).where(FhirResource.patient_id == patient_id)
        )
    ).all()
    choices = (
        await db.scalars(
            select(PatientRequestChoice).where(PatientRequestChoice.patient_id == patient_id)
        )
    ).all()

    audit_ev = await record_audit_event(
        db,
        entity_type="dpdp",
        entity_id=patient.id,
        event_type="dpdp_data_exported",
        payload={"patient_id": str(patient.id), "actor_sub": user.sub},
    )
    await db.commit()

    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "audit_event_id": str(audit_ev.id),
        "patient": {
            "id": str(patient.id),
            "name": patient.name,
            "phone": patient.phone,
            "abha_id": patient.abha_id,
            "abdm_verified": patient.abdm_verified,
            "erased_at": patient.erased_at.isoformat() if patient.erased_at else None,
        },
        "consents": [
            {
                "id": str(c.id),
                "hospital_id": str(c.hospital_id),
                "purpose": c.purpose,
                "scope": c.scope,
                "status": c.status.value,
                "granted_at": c.granted_at.isoformat(),
                "expires_at": c.expires_at.isoformat(),
                "revoked_at": c.revoked_at.isoformat() if c.revoked_at else None,
            }
            for c in consents
        ],
        "reports": [
            {
                "id": str(r.id),
                "hospital_id": str(r.hospital_id),
                "title": r.title,
                "summary": r.summary,
                "s3_region": r.s3_region,
                "sha256_hash": r.sha256_hash,
                "chain_tx_hash": r.chain_tx_hash,
            }
            for r in reports
        ],
        "fhir_resources": [row.resource_json for row in fhir_rows],
        "request_choices": [
            {
                "request_id": str(ch.request_id),
                "chosen_hospital_id": str(ch.chosen_hospital_id),
                "chosen_at": ch.chosen_at.isoformat(),
            }
            for ch in choices
        ],
    }


@router.post("/corrections", response_model=DpdpCorrectionOut)
async def request_data_correction(
    payload: DpdpCorrectionPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(
                    SmartScope.PATIENT_PATIENT_WRITE.value,
                    SmartScope.PATIENT_CONSENT_WRITE.value,
                ),
            )
        ),
    ],
) -> DpdpCorrectionOut:
    """Correct inaccurate off-chain patient identity records and sync FHIR Patient resource."""
    _assert_self_patient(user, payload.patient_id)
    patient = await db.get(Patient, payload.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")
    if patient.erased_at is not None:
        raise HTTPException(status_code=409, detail="Erased patient record cannot be modified.")

    updated_fields: list[str] = []
    if payload.name is not None:
        patient.name = payload.name
        updated_fields.append("name")
    if payload.phone is not None:
        patient.phone = payload.phone
        updated_fields.append("phone")
    if payload.abha_id is not None:
        patient.abha_id = payload.abha_id
        updated_fields.append("abha_id")

    fhir_patients = (
        await db.scalars(
            select(FhirResource).where(
                FhirResource.patient_id == patient.id,
                FhirResource.resource_type == "Patient",
            )
        )
    ).all()
    for fp in fhir_patients:
        updated_json = dict(fp.resource_json)
        if payload.name is not None:
            updated_json["name"] = [{"text": payload.name}]
        if payload.phone is not None:
            updated_json["telecom"] = [{"system": "phone", "value": payload.phone}]
        fp.resource_json = updated_json

    audit_ev = await record_audit_event(
        db,
        entity_type="dpdp",
        entity_id=patient.id,
        event_type="dpdp_correction_applied",
        payload={
            "patient_id": str(patient.id),
            "fields": updated_fields,
            "reason": payload.reason,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(patient)

    return DpdpCorrectionOut(
        patient_id=patient.id,
        name=patient.name,
        phone=patient.phone,
        abha_id=patient.abha_id,
        updated_fhir_patient_records=len(fhir_patients),
        audit_event_id=audit_ev.id,
    )


@router.post("/erasure", response_model=DpdpErasureOut)
async def request_data_erasure(
    payload: DpdpErasurePayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(
                    SmartScope.PATIENT_PATIENT_WRITE.value,
                    SmartScope.PATIENT_CONSENT_WRITE.value,
                ),
            )
        ),
    ],
) -> DpdpErasureOut:
    """Erase off-chain S3/FHIR/PII records while preserving non-PII on-chain hashes."""
    _assert_self_patient(user, payload.patient_id)
    patient = await db.get(Patient, payload.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    now = datetime.now(UTC)

    # 1. Delete encrypted S3 objects & DB report rows
    reports = (
        await db.scalars(
            select(PatientReport).where(PatientReport.patient_id == patient.id)
        )
    ).all()
    deleted_s3 = 0
    for report in reports:
        storage.delete_encrypted_object(
            s3_bucket=report.s3_bucket,
            s3_object_key=report.s3_object_key,
        )
        deleted_s3 += 1

    # 2. Delete off-chain FHIR resources & report rows
    fhir_del = await db.execute(
        delete(FhirResource).where(FhirResource.patient_id == patient.id)
    )
    report_del = await db.execute(
        delete(PatientReport).where(PatientReport.patient_id == patient.id)
    )

    # 3. Revoke all active consents immediately
    consents = (
        await db.scalars(
            select(PatientConsent).where(
                PatientConsent.patient_id == patient.id,
                PatientConsent.status == ConsentStatus.GRANTED,
            )
        )
    ).all()
    for consent in consents:
        consent.status = ConsentStatus.REVOKED
        consent.revoked_at = now
        await record_audit_event(
            db,
            entity_type="consent",
            entity_id=consent.id,
            event_type="consent_revoked",
            payload={"patient_id": str(patient.id), "reason": "dpdp_erasure"},
        )

    # 4. Anonymize off-chain PII; retain only non-PII audit & on-chain hashes
    patient.name = "ERASED"
    patient.phone = f"ERASED-{patient.id.hex[:12]}"
    patient.abha_id = None
    patient.abdm_verified = False
    patient.erased_at = now

    await record_audit_event(
        db,
        entity_type="dpdp",
        entity_id=patient.id,
        event_type="dpdp_erasure_completed",
        payload={
            "patient_id": str(patient.id),
            "deleted_s3_objects": deleted_s3,
            "reason": payload.reason,
            "actor_sub": user.sub,
        },
    )
    await db.commit()

    return DpdpErasureOut(
        patient_id=patient.id,
        erased_at=now,
        deleted_s3_objects=deleted_s3,
        deleted_report_rows=int(report_del.rowcount or len(reports)),
        deleted_fhir_resources=int(fhir_del.rowcount or 0),
        revoked_consents=len(consents),
        chain_hashes_preserved=True,
    )


@router.get("/consents/history", response_model=DpdpConsentHistoryOut)
async def get_dpdp_consent_history(
    patient_id: Annotated[UUID, Query()],
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(SmartScope.PATIENT_CONSENT_READ.value,),
            )
        ),
    ],
) -> DpdpConsentHistoryOut:
    """Return full chronological DPDP consent & access log history for the patient."""
    _assert_self_patient(user, patient_id)
    patient = await db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    consent_rows = (
        await db.execute(
            select(PatientConsent, Hospital.name.label("hospital_name"))
            .join(Hospital, Hospital.id == PatientConsent.hospital_id)
            .where(PatientConsent.patient_id == patient_id)
            .order_by(PatientConsent.granted_at.desc())
        )
    ).all()

    consent_ids = [row.PatientConsent.id for row in consent_rows]
    consent_tx_by_id: dict[UUID, str] = {}
    if consent_ids:
        consent_audits = (
            await db.scalars(
                select(AuditEvent).where(
                    AuditEvent.entity_type == "consent",
                    AuditEvent.entity_id.in_(consent_ids),
                    AuditEvent.chain_tx_hash.is_not(None),
                )
            )
        ).all()
        for ev in consent_audits:
            if ev.chain_tx_hash:
                consent_tx_by_id[ev.entity_id] = ev.chain_tx_hash

    recent_access = (
        await db.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_type.in_(["report_access", "fhir_access", "dpdp"]))
            .order_by(AuditEvent.created_at.desc())
            .limit(100)
        )
    ).all()
    patient_access = [
        ev
        for ev in recent_access
        if (ev.payload_json or {}).get("patient_id") == str(patient_id)
        or ev.entity_id == patient_id
    ]

    return DpdpConsentHistoryOut(
        patient_id=patient_id,
        consents=[
            ConsentHistoryEntry(
                id=row.PatientConsent.id,
                hospital_id=row.PatientConsent.hospital_id,
                hospital_name=row.hospital_name,
                purpose=row.PatientConsent.purpose,
                scope=row.PatientConsent.scope,
                status=row.PatientConsent.status.value,
                granted_at=row.PatientConsent.granted_at,
                expires_at=row.PatientConsent.expires_at,
                revoked_at=row.PatientConsent.revoked_at,
                chain_tx_hash=consent_tx_by_id.get(row.PatientConsent.id),
            )
            for row in consent_rows
        ],
        access_logs=[
            AccessAuditEntry(
                audit_event_id=ev.id,
                entity_type=ev.entity_type,
                event_type=ev.event_type,
                actor_sub=(ev.payload_json or {}).get("actor_sub"),
                hospital_id=(ev.payload_json or {}).get("hospital_id"),
                purpose=(ev.payload_json or {}).get("purpose"),
                chain_tx_hash=ev.chain_tx_hash,
                created_at=ev.created_at,
            )
            for ev in patient_access
        ],
    )
