"""Patient-facing REST API endpoints protected by JWT, RBAC, and SMART scopes."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from geoalchemy2.functions import ST_Distance
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import (
    AuthenticatedUser,
    UserRole,
    get_oauth_signing_key_manager,
    require_access,
)
from app.models.hospital import Hospital
from app.models.patient import Patient, generate_patient_uid
from app.models.patient_consent import ConsentStatus, PatientConsent, PatientRequestChoice
from app.models.patient_link_request import LinkRequestStatus, PatientLinkRequest
from app.models.patient_report import PatientReport
from app.models.request import Request, RequestStatus
from app.models.request_response import RequestResponse, ResponseStatus
from app.schemas.patient import (
    ChooseHospitalPayload,
    ChooseHospitalResultOut,
    CreatePatientReportPayload,
    GrantConsentPayload,
    PatientAcceptedHospitalOut,
    PatientConsentOut,
    PatientLinkRequestOut,
    PatientOtpAuthPayload,
    PatientProfileOut,
    PatientReportOut,
    PatientRequestResponsesOut,
    RespondLinkRequestPayload,
)
from app.services.audit import record_audit_event
from app.services.consent import (
    authorize_patient_record_access,
    require_valid_consent_for_hospital,
)
from app.services.crypto_storage import (
    EncryptedReportStorageService,
    get_report_storage_service,
)
from app.services.report_files import load_report_file_bytes

router = APIRouter()

PLACEHOLDER_OTP = "123456"

_PATIENT_DEFAULT_SCOPES = [
    SmartScope.PATIENT_PATIENT_READ.value,
    SmartScope.PATIENT_PATIENT_WRITE.value,
    SmartScope.PATIENT_OBSERVATION_READ.value,
    SmartScope.PATIENT_OBSERVATION_WRITE.value,
    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
    SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
    SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
    SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
    SmartScope.PATIENT_CONSENT_READ.value,
    SmartScope.PATIENT_CONSENT_WRITE.value,
    SmartScope.PATIENT_REQUEST_READ.value,
    SmartScope.PATIENT_REQUEST_WRITE.value,
]


def _enforce_patient_ownership(user: AuthenticatedUser, patient_id: UUID) -> None:
    """Ensure patient tokens can only access or modify their own records."""
    if UserRole.PATIENT in user.roles and user.patient_id is not None:
        if user.patient_id != patient_id:
            raise HTTPException(
                status_code=403,
                detail="Token patient_id does not match requested patient_id.",
            )


@router.post("/auth/login", response_model=PatientProfileOut)
async def patient_otp_login(
    payload: PatientOtpAuthPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PatientProfileOut:
    """Development phone OTP placeholder (disabled in production in favor of Keycloak PKCE)."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=403,
            detail="Use Keycloak OAuth 2.0 Authorization Code + PKCE in production.",
        )

    if payload.otp != PLACEHOLDER_OTP:
        raise HTTPException(
            status_code=401,
            detail="Invalid OTP. Use 123456 for local development.",
        )

    patient = (
        await db.scalars(select(Patient).where(Patient.phone == payload.phone))
    ).one_or_none()
    if patient is None:
        uid = generate_patient_uid()
        for _ in range(10):
            exists = (
                await db.scalars(select(Patient.id).where(Patient.uid == uid))
            ).first()
            if exists is None:
                break
            uid = generate_patient_uid()
        patient = Patient(
            uid=uid,
            name=payload.name or "MediLink Patient",
            phone=payload.phone,
            abha_id=payload.abha_id,
            keycloak_sub=f"kc-patient-{uuid4().hex[:12]}",
        )
        db.add(patient)
        await db.commit()
        await db.refresh(patient)

    ttl = min(settings.ACCESS_TOKEN_TTL_SECONDS, settings.MAX_TOKEN_TTL_SECONDS)
    key_mgr = get_oauth_signing_key_manager(settings)
    access_token = key_mgr.issue_patient_token(
        issuer=settings.oauth_issuer,
        audience=settings.KEYCLOAK_AUDIENCE,
        sub=patient.keycloak_sub,
        patient_id=patient.id,
        name=patient.name,
        scopes=_PATIENT_DEFAULT_SCOPES,
        ttl_seconds=ttl,
    )

    profile = PatientProfileOut.model_validate(patient)
    return profile.model_copy(update={"access_token": access_token})


@router.get("/requests/{request_id}/responses", response_model=PatientRequestResponsesOut)
async def get_patient_request_responses(
    request_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(
                    SmartScope.PATIENT_REQUEST_READ.value,
                    SmartScope.PATIENT_OBSERVATION_READ.value,
                ),
            )
        ),
    ],
) -> PatientRequestResponsesOut:
    """List hospitals that accepted a request with distance, ETA, and notes."""
    req_row = (
        await db.execute(
            select(
                Request,
                Hospital.name.label("hospital_name"),
                Hospital.location.label("hospital_location"),
            )
            .join(Hospital, Hospital.id == Request.hospital_id)
            .where(Request.id == request_id)
        )
    ).one_or_none()
    if req_row is None:
        raise HTTPException(status_code=404, detail=f"Request '{request_id}' not found.")

    req: Request = req_row.Request
    choice = (
        await db.scalars(
            select(PatientRequestChoice).where(
                PatientRequestChoice.request_id == request_id
            )
        )
    ).one_or_none()
    chosen_hospital_id = choice.chosen_hospital_id if choice else None

    rows = (
        await db.execute(
            select(
                RequestResponse,
                Hospital,
                ST_Distance(Hospital.location, req_row.hospital_location).label(
                    "distance_meters"
                ),
            )
            .join(Hospital, Hospital.id == RequestResponse.responding_hospital_id)
            .where(
                RequestResponse.request_id == request_id,
                RequestResponse.status == ResponseStatus.ACCEPTED,
            )
            .order_by(RequestResponse.eta_minutes.asc().nulls_last())
        )
    ).all()

    return PatientRequestResponsesOut(
        request_id=req.id,
        requesting_hospital_name=req_row.hospital_name,
        resource_type=req.resource_type,
        resource_name=req.resource_name,
        quantity=req.quantity,
        urgency=req.urgency,
        status=req.status,
        current_radius_km=req.current_radius_km,
        chosen_hospital_id=chosen_hospital_id,
        accepted_hospitals=[
            PatientAcceptedHospitalOut(
                response_id=row.RequestResponse.id,
                hospital_id=row.Hospital.id,
                hospital_name=row.Hospital.name,
                hospital_address=row.Hospital.address,
                hospital_contact=row.Hospital.contact,
                distance_km=round(float(row.distance_meters) / 1000.0, 2),
                eta_minutes=row.RequestResponse.eta_minutes,
                note=row.RequestResponse.note,
                responded_at=row.RequestResponse.responded_at,
                is_chosen=(row.Hospital.id == chosen_hospital_id),
            )
            for row in rows
        ],
    )


@router.post("/requests/{request_id}/choose", response_model=ChooseHospitalResultOut)
async def choose_hospital_for_request(
    request_id: UUID,
    payload: ChooseHospitalPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(
                    SmartScope.PATIENT_REQUEST_WRITE.value,
                    SmartScope.PATIENT_CONSENT_WRITE.value,
                ),
            )
        ),
    ],
) -> ChooseHospitalResultOut:
    """Record the patient's chosen accepting hospital and grant DPDP consent."""
    _enforce_patient_ownership(user, payload.patient_id)

    req = (
        await db.execute(
            select(Request).where(Request.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status_code=404, detail=f"Request '{request_id}' not found.")

    if req.status in (RequestStatus.CLOSED, RequestStatus.EXPIRED):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot choose hospital for request in status '{req.status.value}'.",
        )

    patient = await db.get(Patient, payload.patient_id)
    if patient is None:
        raise HTTPException(
            status_code=404,
            detail=f"Patient '{payload.patient_id}' not found.",
        )

    accepted_row = (
        await db.execute(
            select(RequestResponse, Hospital)
            .join(Hospital, Hospital.id == RequestResponse.responding_hospital_id)
            .where(
                RequestResponse.request_id == request_id,
                RequestResponse.responding_hospital_id == payload.hospital_id,
                RequestResponse.status == ResponseStatus.ACCEPTED,
            )
        )
    ).one_or_none()
    if accepted_row is None:
        raise HTTPException(
            status_code=400,
            detail="Selected hospital has not accepted this request.",
        )

    chosen_hospital: Hospital = accepted_row.Hospital
    existing_choice = (
        await db.scalars(
            select(PatientRequestChoice).where(
                PatientRequestChoice.request_id == request_id
            )
        )
    ).one_or_none()

    if existing_choice is not None:
        if (
            existing_choice.chosen_hospital_id == payload.hospital_id
            and existing_choice.patient_id == payload.patient_id
        ):
            existing_consent = (
                await db.scalars(
                    select(PatientConsent).where(
                        PatientConsent.request_id == request_id,
                        PatientConsent.patient_id == payload.patient_id,
                        PatientConsent.hospital_id == payload.hospital_id,
                    )
                )
            ).first()
            if existing_consent is not None:
                return ChooseHospitalResultOut(
                    request_id=request_id,
                    patient_id=payload.patient_id,
                    chosen_hospital_id=chosen_hospital.id,
                    chosen_hospital_name=chosen_hospital.name,
                    consent_id=existing_consent.id,
                    chosen_at=existing_choice.chosen_at,
                )
        raise HTTPException(
            status_code=409,
            detail="A hospital has already been chosen for this request.",
        )

    now = datetime.now(UTC)
    choice = PatientRequestChoice(
        request_id=request_id,
        patient_id=payload.patient_id,
        chosen_hospital_id=chosen_hospital.id,
        chosen_at=now,
    )
    consent = PatientConsent(
        patient_id=payload.patient_id,
        hospital_id=chosen_hospital.id,
        request_id=request_id,
        purpose="emergency_care_fulfillment",
        scope="fhir:DiagnosticReport,DocumentReference",
        status=ConsentStatus.GRANTED,
        granted_at=now,
        expires_at=now + timedelta(hours=72),
    )
    db.add_all([choice, consent])
    await db.flush()

    await record_audit_event(
        db,
        entity_type="request",
        entity_id=request_id,
        event_type="patient_hospital_chosen",
        payload={
            "chosen_hospital_id": str(chosen_hospital.id),
            "consent_id": str(consent.id),
        },
    )
    await record_audit_event(
        db,
        entity_type="consent",
        entity_id=consent.id,
        event_type="consent_granted",
        payload={
            "hospital_id": str(chosen_hospital.id),
            "purpose": consent.purpose,
            "scope": consent.scope,
        },
    )
    await db.commit()

    return ChooseHospitalResultOut(
        request_id=request_id,
        patient_id=payload.patient_id,
        chosen_hospital_id=chosen_hospital.id,
        chosen_hospital_name=chosen_hospital.name,
        consent_id=consent.id,
        chosen_at=choice.chosen_at,
    )


@router.post("/reports", response_model=PatientReportOut, status_code=201)
async def create_patient_report_metadata(
    payload: CreatePatientReportPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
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
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> PatientReportOut:
    """Register encrypted S3 (ap-south-1) HL7 FHIR report metadata under active DPDP consent."""
    if user.hospital_id is not None and user.hospital_id != payload.hospital_id:
        raise HTTPException(
            status_code=403,
            detail="Token hospital_id does not match report hospital_id.",
        )

    hospital = await db.get(Hospital, payload.hospital_id)
    if hospital is None or not hospital.verified:
        raise HTTPException(status_code=404, detail="Verified hospital not found.")

    patient = await db.get(Patient, payload.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    await require_valid_consent_for_hospital(
        db,
        patient_id=payload.patient_id,
        hospital_id=payload.hospital_id,
        actor_sub=user.sub,
        resource_ref="POST /patient/reports",
    )

    report = PatientReport(
        patient_id=payload.patient_id,
        hospital_id=payload.hospital_id,
        fhir_resource_type=payload.fhir_resource_type,
        title=payload.title,
        summary=payload.summary,
        report_date=payload.report_date,
        s3_bucket=payload.s3_bucket,
        s3_object_key=payload.s3_object_key,
        s3_region=payload.s3_region,
        sha256_hash=payload.sha256_hash.lower(),
    )
    db.add(report)
    await db.flush()

    await record_audit_event(
        db,
        entity_type="report",
        entity_id=report.id,
        event_type="report_metadata_registered",
        payload={
            "hospital_id": str(payload.hospital_id),
            "sha256_hash": report.sha256_hash,
            "s3_region": report.s3_region,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(report)

    return PatientReportOut(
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
    )


@router.get("/reports", response_model=list[PatientReportOut])
async def list_patient_reports(
    db: Annotated[AsyncSession, Depends(get_db)],
    patient_id: Annotated[UUID, Query()],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.PATIENT,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.PATIENT_OBSERVATION_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> list[PatientReportOut]:
    """List read-only previous HL7 FHIR R4 reports for a patient."""
    await authorize_patient_record_access(
        db,
        user=user,
        patient_id=patient_id,
        resource_ref="GET /patient/reports",
        entity_type="report_access",
        extra_audit_payload={"action": "list_reports"},
    )

    rows = (
        await db.execute(
            select(PatientReport, Hospital.name.label("hospital_name"))
            .join(Hospital, Hospital.id == PatientReport.hospital_id)
            .where(PatientReport.patient_id == patient_id)
            .order_by(PatientReport.report_date.desc())
        )
    ).all()

    return [
        PatientReportOut(
            id=row.PatientReport.id,
            patient_id=row.PatientReport.patient_id,
            hospital_id=row.PatientReport.hospital_id,
            hospital_name=row.hospital_name,
            fhir_resource_type=row.PatientReport.fhir_resource_type,
            title=row.PatientReport.title,
            summary=row.PatientReport.summary,
            report_date=row.PatientReport.report_date,
            s3_region=row.PatientReport.s3_region,
            sha256_hash=row.PatientReport.sha256_hash,
            content_type=row.PatientReport.content_type,
            original_filename=row.PatientReport.original_filename,
            file_size_bytes=row.PatientReport.file_size_bytes,
        )
        for row in rows
    ]


@router.get("/reports/{report_id}/file")
async def download_patient_report_attachment(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
    patient_id: Annotated[UUID | None, Query()] = None,
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.PATIENT,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
                    SmartScope.PATIENT_OBSERVATION_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ] = None,
) -> Response:
    """Download an attached PDF or image medical report for the owning patient."""
    report = await db.get(PatientReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")

    target_patient_id = patient_id or report.patient_id
    if report.patient_id != target_patient_id:
        raise HTTPException(status_code=404, detail="Report not found.")

    await authorize_patient_record_access(
        db,
        user=user,
        patient_id=target_patient_id,
        resource_ref=f"GET /patient/reports/{report_id}/file",
        entity_type="report_access",
        entity_id=report_id,
        extra_audit_payload={"report_id": str(report_id), "action": "download_attachment"},
    )

    content, media_type, filename = load_report_file_bytes(
        report=report,
        storage=storage,
        settings=settings,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/reports/{report_id}", response_model=PatientReportOut)
async def get_patient_report_detail(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    patient_id: Annotated[UUID, Query()],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.PATIENT,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.PATIENT_OBSERVATION_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> PatientReportOut:
    """Return read-only detail for a single patient medical report."""
    await authorize_patient_record_access(
        db,
        user=user,
        patient_id=patient_id,
        resource_ref=f"GET /patient/reports/{report_id}",
        entity_type="report_access",
        entity_id=report_id,
        extra_audit_payload={"report_id": str(report_id), "action": "read_report_metadata"},
    )

    row = (
        await db.execute(
            select(PatientReport, Hospital.name.label("hospital_name"))
            .join(Hospital, Hospital.id == PatientReport.hospital_id)
            .where(
                PatientReport.id == report_id,
                PatientReport.patient_id == patient_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Report not found.")

    return PatientReportOut(
        id=row.PatientReport.id,
        patient_id=row.PatientReport.patient_id,
        hospital_id=row.PatientReport.hospital_id,
        hospital_name=row.hospital_name,
        fhir_resource_type=row.PatientReport.fhir_resource_type,
        title=row.PatientReport.title,
        summary=row.PatientReport.summary,
        report_date=row.PatientReport.report_date,
        s3_region=row.PatientReport.s3_region,
        sha256_hash=row.PatientReport.sha256_hash,
    )


@router.post("/consents", response_model=PatientConsentOut, status_code=201)
async def grant_patient_consent(
    payload: GrantConsentPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(SmartScope.PATIENT_CONSENT_WRITE.value,),
            )
        ),
    ],
) -> PatientConsentOut:
    """Grant explicit DPDP consent for a hospital with a specific purpose and expiry."""
    _enforce_patient_ownership(user, payload.patient_id)

    patient = await db.get(Patient, payload.patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    hospital = await db.get(Hospital, payload.hospital_id)
    if hospital is None or not hospital.verified:
        raise HTTPException(status_code=404, detail="Verified hospital not found.")

    now = datetime.now(UTC)
    resolved_expires_at = (
        payload.expires_at
        if payload.expires_at is not None
        else now + timedelta(hours=payload.expires_in_hours)
    )
    if resolved_expires_at.tzinfo is None:
        resolved_expires_at = resolved_expires_at.replace(tzinfo=UTC)
    if resolved_expires_at <= now:
        raise HTTPException(
            status_code=422,
            detail="Consent expires_at timestamp must be in the future.",
        )

    consent = PatientConsent(
        patient_id=payload.patient_id,
        hospital_id=payload.hospital_id,
        request_id=payload.request_id,
        purpose=payload.purpose,
        scope=payload.scope,
        status=ConsentStatus.GRANTED,
        granted_at=now,
        expires_at=resolved_expires_at,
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
            "purpose": consent.purpose,
            "scope": consent.scope,
            "expires_at": resolved_expires_at.isoformat(),
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(consent)

    return PatientConsentOut(
        id=consent.id,
        patient_id=consent.patient_id,
        hospital_id=consent.hospital_id,
        hospital_name=hospital.name,
        request_id=consent.request_id,
        purpose=consent.purpose,
        scope=consent.scope,
        status=consent.status,
        granted_at=consent.granted_at,
        expires_at=consent.expires_at,
        revoked_at=consent.revoked_at,
    )


@router.get("/consents", response_model=list[PatientConsentOut])
async def list_patient_consents(
    db: Annotated[AsyncSession, Depends(get_db)],
    patient_id: Annotated[UUID, Query()],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(SmartScope.PATIENT_CONSENT_READ.value,),
            )
        ),
    ],
) -> list[PatientConsentOut]:
    """List hospitals granted or revoked consent to access the patient's data."""
    _enforce_patient_ownership(user, patient_id)

    rows = (
        await db.execute(
            select(PatientConsent, Hospital.name.label("hospital_name"))
            .join(Hospital, Hospital.id == PatientConsent.hospital_id)
            .where(PatientConsent.patient_id == patient_id)
            .order_by(PatientConsent.granted_at.desc())
        )
    ).all()

    return [
        PatientConsentOut(
            id=row.PatientConsent.id,
            patient_id=row.PatientConsent.patient_id,
            hospital_id=row.PatientConsent.hospital_id,
            hospital_name=row.hospital_name,
            request_id=row.PatientConsent.request_id,
            purpose=row.PatientConsent.purpose,
            scope=row.PatientConsent.scope,
            status=row.PatientConsent.status,
            granted_at=row.PatientConsent.granted_at,
            expires_at=row.PatientConsent.expires_at,
            revoked_at=row.PatientConsent.revoked_at,
        )
        for row in rows
    ]


async def _revoke_consent_record(
    db: AsyncSession,
    *,
    consent_id: UUID,
    patient_id: UUID,
) -> PatientConsentOut:
    """Revoke a patient's DPDP consent grant idempotently and record audit trail."""
    row = (
        await db.execute(
            select(PatientConsent, Hospital.name.label("hospital_name"))
            .join(Hospital, Hospital.id == PatientConsent.hospital_id)
            .where(
                PatientConsent.id == consent_id,
                PatientConsent.patient_id == patient_id,
            )
            .with_for_update()
        )
    ).one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="Consent grant not found.")

    consent: PatientConsent = row.PatientConsent
    if consent.status != ConsentStatus.REVOKED:
        consent.status = ConsentStatus.REVOKED
        consent.revoked_at = datetime.now(UTC)
        await record_audit_event(
            db,
            entity_type="consent",
            entity_id=consent.id,
            event_type="consent_revoked",
            payload={"hospital_id": str(consent.hospital_id)},
        )
        await db.commit()
        await db.refresh(consent)

    return PatientConsentOut(
        id=consent.id,
        patient_id=consent.patient_id,
        hospital_id=consent.hospital_id,
        hospital_name=row.hospital_name,
        request_id=consent.request_id,
        purpose=consent.purpose,
        scope=consent.scope,
        status=consent.status,
        granted_at=consent.granted_at,
        expires_at=consent.expires_at,
        revoked_at=consent.revoked_at,
    )


@router.delete("/consents", response_model=PatientConsentOut)
async def revoke_patient_consent_by_query(
    db: Annotated[AsyncSession, Depends(get_db)],
    consent_id: Annotated[UUID, Query()],
    patient_id: Annotated[UUID, Query()],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(SmartScope.PATIENT_CONSENT_WRITE.value,),
            )
        ),
    ],
) -> PatientConsentOut:
    """Revoke consent via DELETE /patient/consents?consent_id=...&patient_id=..."""
    _enforce_patient_ownership(user, patient_id)
    return await _revoke_consent_record(
        db,
        consent_id=consent_id,
        patient_id=patient_id,
    )


@router.delete("/consents/{consent_id}", response_model=PatientConsentOut)
async def revoke_patient_consent_by_path(
    consent_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    patient_id: Annotated[UUID, Query()],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(SmartScope.PATIENT_CONSENT_WRITE.value,),
            )
        ),
    ],
) -> PatientConsentOut:
    """Revoke consent via DELETE /patient/consents/{consent_id}?patient_id=..."""
    _enforce_patient_ownership(user, patient_id)
    return await _revoke_consent_record(
        db,
        consent_id=consent_id,
        patient_id=patient_id,
    )


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes to UTC for safe comparisons."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


@router.get("/links/pending", response_model=list[PatientLinkRequestOut])
async def list_pending_link_requests(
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
    patient_id: Annotated[UUID | None, Query()] = None,
) -> list[PatientLinkRequestOut]:
    """List pending hospital link requests awaiting patient confirmation popup."""
    target_patient_id = patient_id or user.patient_id
    if target_patient_id is None:
        raise HTTPException(status_code=403, detail="Patient identity claim missing from token.")
    _enforce_patient_ownership(user, target_patient_id)

    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(
                PatientLinkRequest,
                Hospital.name.label("hospital_name"),
                Patient.name.label("patient_name"),
                Patient.uid.label("patient_uid"),
            )
            .join(Hospital, Hospital.id == PatientLinkRequest.hospital_id)
            .join(Patient, Patient.id == PatientLinkRequest.patient_id)
            .where(
                PatientLinkRequest.patient_id == target_patient_id,
                PatientLinkRequest.status == LinkRequestStatus.PENDING,
            )
            .order_by(PatientLinkRequest.created_at.desc())
        )
    ).all()

    active: list[PatientLinkRequestOut] = []
    expired_any = False
    for row in rows:
        link = row.PatientLinkRequest
        if _as_utc(link.expires_at) <= now:
            link.status = LinkRequestStatus.EXPIRED
            expired_any = True
            continue
        active.append(
            PatientLinkRequestOut(
                id=link.id,
                hospital_id=link.hospital_id,
                hospital_name=row.hospital_name,
                patient_uid=row.patient_uid,
                status=link.status,
                patient_id=link.patient_id,
                patient_name=row.patient_name,
                consent_id=link.consent_id,
                created_at=link.created_at,
                expires_at=link.expires_at,
                responded_at=link.responded_at,
            )
        )

    if expired_any:
        await db.commit()

    return active


@router.post("/links/{link_id}/respond", response_model=PatientLinkRequestOut)
async def respond_to_link_request(
    link_id: UUID,
    payload: RespondLinkRequestPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(UserRole.PATIENT,),
                scopes=(SmartScope.PATIENT_CONSENT_WRITE.value,),
            )
        ),
    ],
) -> PatientLinkRequestOut:
    """Confirm or reject a hospital link request from the patient's mobile device."""
    row = (
        await db.execute(
            select(
                PatientLinkRequest,
                Hospital.name.label("hospital_name"),
                Patient.name.label("patient_name"),
                Patient.uid.label("patient_uid"),
            )
            .join(Hospital, Hospital.id == PatientLinkRequest.hospital_id)
            .join(Patient, Patient.id == PatientLinkRequest.patient_id)
            .where(PatientLinkRequest.id == link_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Link request not found.")

    link = row.PatientLinkRequest
    _enforce_patient_ownership(user, link.patient_id)

    now = datetime.now(UTC)
    if link.status != LinkRequestStatus.PENDING:
        raise HTTPException(
            status_code=409,
            detail=f"Link request has already been {link.status.value}.",
        )
    if _as_utc(link.expires_at) <= now:
        link.status = LinkRequestStatus.EXPIRED
        await db.commit()
        raise HTTPException(status_code=409, detail="Link request has expired.")

    if payload.action == "confirm":
        expires_at = now + timedelta(hours=72)
        consent = PatientConsent(
            patient_id=link.patient_id,
            hospital_id=link.hospital_id,
            request_id=None,
            purpose=link.purpose,
            scope=link.scope,
            status=ConsentStatus.GRANTED,
            granted_at=now,
            expires_at=expires_at,
        )
        db.add(consent)
        await db.flush()

        link.status = LinkRequestStatus.CONFIRMED
        link.consent_id = consent.id
        link.responded_at = now

        await record_audit_event(
            db,
            entity_type="consent",
            entity_id=consent.id,
            event_type="consent_granted",
            payload={
                "patient_id": str(link.patient_id),
                "hospital_id": str(link.hospital_id),
                "purpose": consent.purpose,
                "scope": consent.scope,
                "expires_at": expires_at.isoformat(),
                "link_request_id": str(link.id),
                "actor_sub": user.sub,
            },
        )
        await record_audit_event(
            db,
            entity_type="patient_link",
            entity_id=link.id,
            event_type="link_confirmed",
            payload={
                "patient_id": str(link.patient_id),
                "patient_uid": row.patient_uid,
                "hospital_id": str(link.hospital_id),
                "consent_id": str(consent.id),
                "actor_sub": user.sub,
            },
        )
    else:
        link.status = LinkRequestStatus.REJECTED
        link.responded_at = now
        await record_audit_event(
            db,
            entity_type="patient_link",
            entity_id=link.id,
            event_type="link_rejected",
            payload={
                "patient_id": str(link.patient_id),
                "patient_uid": row.patient_uid,
                "hospital_id": str(link.hospital_id),
                "actor_sub": user.sub,
            },
        )

    await db.commit()
    await db.refresh(link)

    return PatientLinkRequestOut(
        id=link.id,
        hospital_id=link.hospital_id,
        hospital_name=row.hospital_name,
        patient_uid=row.patient_uid,
        status=link.status,
        patient_id=link.patient_id,
        patient_name=row.patient_name,
        consent_id=link.consent_id,
        created_at=link.created_at,
        expires_at=link.expires_at,
        responded_at=link.responded_at,
    )
