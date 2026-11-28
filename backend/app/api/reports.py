"""Encrypted report upload (AES-256-GCM + KMS + S3 ap-south-1), download, and verify."""

import base64
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fhir.resources.R4B.documentreference import DocumentReference as FhirDocumentReference
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.metrics import TAMPER_DETECTED_TOTAL
from app.core.scopes import SmartScope
from app.core.security import AuthenticatedUser, UserRole, require_access
from app.models.fhir_resource import FhirResource
from app.models.hospital import Hospital
from app.models.patient import Patient
from app.models.patient_report import PatientReport
from app.schemas.patient import EncryptedReportOut, ReportIntegrityOut
from app.services.audit import record_audit_event
from app.services.chain import get_besu_chain_client
from app.services.consent import (
    authorize_patient_record_access,
    require_valid_consent_for_hospital,
)
from app.services.crypto_storage import (
    EncryptedReportStorageService,
    StorageObjectNotFoundError,
    TamperDetectedError,
    get_report_storage_service,
)

router = APIRouter()

MAX_REPORT_BYTES = 20 * 1024 * 1024  # 20 MiB

_ALL_CLINICAL_ROLES = (
    UserRole.PATIENT,
    UserRole.HOSPITAL_ADMIN,
    UserRole.HOSPITAL_STAFF,
    UserRole.EXTERNAL_HIS,
)


@router.post("/upload", response_model=EncryptedReportOut, status_code=201)
async def upload_encrypted_report(
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_ALL_CLINICAL_ROLES,
                scopes=(
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
    file: Annotated[UploadFile, File(...)],
    patient_id: Annotated[UUID, Form()],
    hospital_id: Annotated[UUID, Form()],
    title: Annotated[str, Form(min_length=2, max_length=255)],
    summary: Annotated[str, Form()] = "Encrypted diagnostic report attachment",
    fhir_resource_type: Annotated[str, Form()] = "DocumentReference",
    report_date: Annotated[datetime | None, Form()] = None,
) -> EncryptedReportOut:
    """Encrypt report bytes client-side-style (AES-256-GCM + KMS), upload to S3 ap-south-1."""
    if UserRole.PATIENT in user.roles:
        if user.patient_id is not None and user.patient_id != patient_id:
            raise HTTPException(
                status_code=403,
                detail="Cannot upload reports for another patient.",
            )
    else:
        if user.hospital_id is not None and user.hospital_id != hospital_id:
            raise HTTPException(status_code=403, detail="Token hospital_id mismatch.")
        await require_valid_consent_for_hospital(
            db,
            patient_id=patient_id,
            hospital_id=hospital_id,
            actor_sub=user.sub,
            resource_ref="POST /reports/upload",
        )

    patient = await db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None or not hospital.verified:
        raise HTTPException(status_code=404, detail="Verified hospital not found.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded report file cannot be empty.")
    if len(raw_bytes) > MAX_REPORT_BYTES:
        raise HTTPException(status_code=413, detail="Report file exceeds 20 MiB limit.")

    content_type = file.content_type or "application/octet-stream"
    filename = file.filename or "report.pdf"
    report_id = uuid4()

    upload_res = storage.encrypt_and_upload(
        report_id=report_id,
        patient_id=patient_id,
        plaintext_bytes=raw_bytes,
        content_type=content_type,
        filename=filename,
    )

    resolved_date = report_date or datetime.now(UTC)
    if resolved_date.tzinfo is None:
        resolved_date = resolved_date.replace(tzinfo=UTC)

    report = PatientReport(
        id=report_id,
        patient_id=patient_id,
        hospital_id=hospital_id,
        fhir_resource_type=fhir_resource_type,
        title=title,
        summary=summary,
        report_date=resolved_date,
        s3_bucket=upload_res.s3_bucket,
        s3_object_key=upload_res.s3_object_key,
        s3_region=upload_res.s3_region,
        sha256_hash=upload_res.sha256_hash,
        encrypted_dek_b64=upload_res.encrypted_dek_b64,
        kms_key_id=upload_res.kms_key_id,
        encryption_alg=upload_res.encryption_alg,
        nonce_b64=upload_res.nonce_b64,
        content_type=content_type,
        original_filename=filename,
        file_size_bytes=upload_res.encrypted_size_bytes,
    )
    db.add(report)
    await db.flush()

    doc_ref_id = uuid4()
    sha_b64 = base64.b64encode(bytes.fromhex(upload_res.sha256_hash)).decode("ascii")
    doc_ref = FhirDocumentReference.model_validate(
        {
            "resourceType": "DocumentReference",
            "id": str(doc_ref_id),
            "status": "current",
            "type": {"text": title},
            "subject": {"reference": f"Patient/{patient_id}"},
            "date": resolved_date.isoformat(),
            "description": summary,
            "content": [
                {
                    "attachment": {
                        "contentType": content_type,
                        "url": f"s3://{upload_res.s3_bucket}/{upload_res.s3_object_key}",
                        "size": upload_res.encrypted_size_bytes,
                        "hash": sha_b64,
                        "title": filename,
                    }
                }
            ],
        }
    )
    doc_json = doc_ref.model_dump(mode="json", exclude_none=True)
    db.add(
        FhirResource(
            id=doc_ref_id,
            resource_type="DocumentReference",
            fhir_id=str(doc_ref_id),
            patient_id=patient_id,
            hospital_id=hospital_id,
            report_id=report.id,
            status="current",
            code=fhir_resource_type,
            category="encrypted-report",
            effective_at=resolved_date,
            resource_json=doc_json,
        )
    )

    await record_audit_event(
        db,
        entity_type="report",
        entity_id=report.id,
        event_type="report_encrypted_uploaded",
        payload={
            "patient_id": str(patient_id),
            "hospital_id": str(hospital_id),
            "s3_bucket": upload_res.s3_bucket,
            "s3_region": upload_res.s3_region,
            "sha256_hash": upload_res.sha256_hash,
            "kms_key_id": upload_res.kms_key_id,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(report)

    return EncryptedReportOut(
        id=report.id,
        patient_id=report.patient_id,
        hospital_id=report.hospital_id,
        hospital_name=hospital.name,
        fhir_resource_type=report.fhir_resource_type,
        title=report.title,
        summary=report.summary,
        report_date=report.report_date,
        s3_region=report.s3_region,
        sha256_hash=report.sha256_hash,
        s3_bucket=report.s3_bucket,
        s3_object_key=report.s3_object_key,
        encryption_alg=report.encryption_alg,
        kms_key_id=report.kms_key_id,
        content_type=report.content_type,
        original_filename=report.original_filename,
        file_size_bytes=report.file_size_bytes,
        chain_tx_hash=report.chain_tx_hash,
        fhir_document_reference_id=doc_ref_id,
    )


@router.get("/{report_id}/download")
async def download_decrypted_report(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_ALL_CLINICAL_ROLES,
                scopes=(
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
                    SmartScope.PATIENT_OBSERVATION_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> Response:
    """Enforce DPDP consent, audit access, unwrap DEK via KMS, and decrypt report bytes."""
    report = await db.get(PatientReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")

    await authorize_patient_record_access(
        db,
        user=user,
        patient_id=report.patient_id,
        resource_ref=f"GET /reports/{report_id}/download",
        entity_type="report_access",
        entity_id=report.id,
        extra_audit_payload={"report_id": str(report.id), "action": "download_decrypted"},
    )

    if not report.encrypted_dek_b64:
        raise HTTPException(
            status_code=409,
            detail="Report metadata has no encrypted binary payload attached.",
        )

    try:
        plaintext = storage.fetch_and_decrypt(
            report_id=report.id,
            patient_id=report.patient_id,
            s3_bucket=report.s3_bucket,
            s3_object_key=report.s3_object_key,
            s3_region=report.s3_region,
            encrypted_dek_b64=report.encrypted_dek_b64,
            content_type=report.content_type,
            expected_sha256=report.sha256_hash,
        )
    except StorageObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TamperDetectedError as exc:
        TAMPER_DETECTED_TOTAL.inc()
        await record_audit_event(
            db,
            entity_type="report",
            entity_id=report.id,
            event_type="report_tamper_detected",
            payload={
                "patient_id": str(report.patient_id),
                "stored_sha256": report.sha256_hash,
                "reason": str(exc),
                "actor_sub": user.sub,
            },
        )
        await db.commit()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return Response(
        content=plaintext,
        media_type=report.content_type,
        headers={
            "X-MediLink-SHA256": report.sha256_hash,
            "X-MediLink-S3-Region": report.s3_region,
            "Content-Disposition": (
                f'inline; filename="{report.original_filename or "report.bin"}"'
            ),
        },
    )


@router.get("/{report_id}/verify", response_model=ReportIntegrityOut)
async def verify_report_integrity(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=_ALL_CLINICAL_ROLES,
                scopes=(
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    on_chain_sha256: Annotated[str | None, Query()] = None,
) -> ReportIntegrityOut:
    """Recompute SHA-256 of S3 encrypted file and compare against DB / on-chain hash."""
    report = (
        await db.scalars(select(PatientReport).where(PatientReport.id == report_id))
    ).one_or_none()
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")

    await authorize_patient_record_access(
        db,
        user=user,
        patient_id=report.patient_id,
        resource_ref=f"GET /reports/{report_id}/verify",
        entity_type="report_access",
        entity_id=report.id,
        extra_audit_payload={"report_id": str(report.id), "action": "verify_integrity"},
    )

    resolved_on_chain_sha256 = on_chain_sha256
    if resolved_on_chain_sha256 is None:
        chain_client = get_besu_chain_client()
        if chain_client is not None:
            try:
                proof = chain_client.get_report_proof(report.id)
                if proof.get("exists") and isinstance(proof.get("report_sha256"), str):
                    resolved_on_chain_sha256 = proof["report_sha256"].removeprefix("0x")
            except Exception:
                resolved_on_chain_sha256 = None

    try:
        result = storage.verify_integrity(
            report_id=report.id,
            patient_id=report.patient_id,
            s3_bucket=report.s3_bucket,
            s3_object_key=report.s3_object_key,
            s3_region=report.s3_region,
            stored_sha256=report.sha256_hash,
            encrypted_dek_b64=report.encrypted_dek_b64,
            content_type=report.content_type,
            on_chain_sha256=resolved_on_chain_sha256,
            chain_tx_hash=report.chain_tx_hash,
        )
    except StorageObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    await record_audit_event(
        db,
        entity_type="report",
        entity_id=report.id,
        event_type=(
            "report_integrity_verified" if result.integrity_verified else "report_tamper_detected"
        ),
        payload={
            "stored_sha256": result.stored_sha256,
            "recomputed_sha256": result.recomputed_sha256,
            "on_chain_sha256": result.on_chain_sha256,
            "integrity_verified": result.integrity_verified,
            "gcm_tag_valid": result.gcm_tag_valid,
            "actor_sub": user.sub,
        },
    )
    await db.commit()

    return ReportIntegrityOut(
        report_id=report.id,
        patient_id=report.patient_id,
        hospital_id=report.hospital_id,
        s3_bucket=report.s3_bucket,
        s3_object_key=report.s3_object_key,
        s3_region=report.s3_region,
        integrity_verified=result.integrity_verified,
        stored_sha256=result.stored_sha256,
        recomputed_sha256=result.recomputed_sha256,
        on_chain_sha256=result.on_chain_sha256,
        chain_tx_hash=result.chain_tx_hash,
        gcm_tag_valid=result.gcm_tag_valid,
        detail=result.detail,
        checked_at=datetime.now(UTC),
    )
