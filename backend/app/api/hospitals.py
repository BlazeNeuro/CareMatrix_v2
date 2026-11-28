"""Hospital registration, listing, dev auth, and spatial lookup endpoints."""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fhir.resources.R4B.documentreference import DocumentReference as FhirDocumentReference
from geoalchemy2 import Geometry
from geoalchemy2.elements import WKTElement
from geoalchemy2.functions import ST_X, ST_Y
from sqlalchemy import cast, select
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
from app.models.fhir_resource import FhirResource
from app.models.hospital import Hospital
from app.models.hospital_user import HospitalUser, HospitalUserRole
from app.models.patient import Patient
from app.models.patient_consent import ConsentStatus, PatientConsent
from app.models.patient_link_request import LinkRequestStatus, PatientLinkRequest
from app.models.patient_report import PatientReport
from app.schemas.hospital import (
    HospitalAuthResponse,
    HospitalDevLoginPayload,
    HospitalNearbyOut,
    HospitalOut,
    HospitalRegisterPayload,
)
from app.schemas.patient import (
    HospitalAddReportPayload,
    HospitalConsentOut,
    HospitalLinkRequestPayload,
    PatientLinkRequestOut,
    PatientReportOut,
)
from app.services.audit import record_audit_event
from app.services.consent import require_valid_consent_for_hospital
from app.services.crypto_storage import (
    EncryptedReportStorageService,
    get_report_storage_service,
)
from app.services.hospital_geo import find_hospitals_within_km
from app.services.report_files import (
    MAX_ATTACHMENT_BYTES,
    load_report_file_bytes,
    persist_local_report_file,
    validate_pdf_or_image,
)

router = APIRouter()

_HOSPITAL_DEFAULT_SCOPES = [
    SmartScope.HOSPITAL_REQUEST_READ.value,
    SmartScope.HOSPITAL_REQUEST_WRITE.value,
    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
    SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
    SmartScope.PATIENT_OBSERVATION_READ.value,
    SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
    SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
]


async def _fetch_hospitals_out(
    db: AsyncSession,
    *,
    verified_only: bool,
) -> list[HospitalOut]:
    """Fetch hospitals with extracted WGS84 latitude/longitude ordered by name."""
    geom_expr = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    stmt = select(
        Hospital,
        ST_Y(geom_expr).label("latitude"),
        ST_X(geom_expr).label("longitude"),
    ).order_by(Hospital.name.asc())

    if verified_only:
        stmt = stmt.where(Hospital.verified.is_(True))

    rows = (await db.execute(stmt)).all()
    return [
        HospitalOut(
            id=row.Hospital.id,
            name=row.Hospital.name,
            registration_no=row.Hospital.registration_no,
            address=row.Hospital.address,
            verified=row.Hospital.verified,
            contact=row.Hospital.contact,
            latitude=float(row.latitude),
            longitude=float(row.longitude),
            created_at=row.Hospital.created_at,
        )
        for row in rows
    ]


def _issue_hospital_session_response(
    *,
    hospital_out: HospitalOut,
    sub: str,
    email: str,
    roles: list[str],
    settings: Settings,
) -> HospitalAuthResponse:
    """Mint a short-lived RS256 Bearer token bound to a hospital node."""
    ttl = min(settings.ACCESS_TOKEN_TTL_SECONDS, settings.MAX_TOKEN_TTL_SECONDS)
    key_mgr = get_oauth_signing_key_manager(settings)
    token = key_mgr.issue_hospital_staff_token(
        issuer=settings.oauth_issuer,
        audience=settings.KEYCLOAK_AUDIENCE,
        sub=sub,
        email=email,
        hospital_id=hospital_out.id,
        roles=roles,
        scopes=_HOSPITAL_DEFAULT_SCOPES,
        ttl_seconds=ttl,
    )
    return HospitalAuthResponse(
        hospital=hospital_out,
        access_token=token,
        expires_in=ttl,
        email=email,
    )


@router.get("/directory", response_model=list[HospitalOut])
async def list_public_hospital_directory(
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[HospitalOut]:
    """Return verified hospitals for the local dev sign-in selector (disabled in production)."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use Keycloak OAuth 2.0 Authorization Code + PKCE in production.",
        )
    return await _fetch_hospitals_out(db, verified_only=True)


@router.post("/register", response_model=HospitalAuthResponse, status_code=201)
async def register_hospital(
    payload: HospitalRegisterPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HospitalAuthResponse:
    """Register a new hospital node and initial admin account, returning an active session."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Self-service registration with instant token issuance is disabled in production."
            ),
        )

    reg_no = payload.registration_no.strip()
    existing_hospital = (
        await db.scalars(select(Hospital).where(Hospital.registration_no == reg_no))
    ).one_or_none()
    if existing_hospital is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Hospital with registration_no '{reg_no}' is already registered.",
        )

    existing_user = (
        await db.scalars(
            select(HospitalUser).where(HospitalUser.email == payload.admin_email)
        )
    ).one_or_none()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{payload.admin_email}' is already registered to a hospital.",
        )

    hospital = Hospital(
        name=payload.name.strip(),
        registration_no=reg_no,
        location=WKTElement(f"POINT({payload.longitude} {payload.latitude})", srid=4326),
        address=payload.address.strip(),
        verified=True,
        contact=payload.contact.strip(),
    )
    db.add(hospital)
    await db.flush()

    sub = f"local-hosp-{uuid4().hex[:12]}"
    staff_user = HospitalUser(
        hospital_id=hospital.id,
        email=payload.admin_email,
        role=HospitalUserRole.ADMIN,
        keycloak_sub=sub,
    )
    db.add(staff_user)

    await record_audit_event(
        db,
        entity_type="hospital",
        entity_id=hospital.id,
        event_type="hospital_registered",
        payload={
            "hospital_id": str(hospital.id),
            "registration_no": reg_no,
            "admin_email": payload.admin_email,
        },
    )
    await db.commit()
    await db.refresh(hospital)

    hospital_out = HospitalOut(
        id=hospital.id,
        name=hospital.name,
        registration_no=hospital.registration_no,
        address=hospital.address,
        verified=hospital.verified,
        contact=hospital.contact,
        latitude=payload.latitude,
        longitude=payload.longitude,
        created_at=hospital.created_at,
    )
    return _issue_hospital_session_response(
        hospital_out=hospital_out,
        sub=sub,
        email=payload.admin_email,
        roles=[UserRole.HOSPITAL_ADMIN.value, UserRole.HOSPITAL_STAFF.value],
        settings=settings,
    )


@router.post("/auth/login", response_model=HospitalAuthResponse)
async def dev_hospital_login(
    payload: HospitalDevLoginPayload,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HospitalAuthResponse:
    """Development hospital staff sign-in issuing a hospital-scoped RS256 Bearer token."""
    if settings.APP_ENV == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use Keycloak OAuth 2.0 Authorization Code + PKCE in production.",
        )

    geom_expr = cast(Hospital.location, Geometry(geometry_type="POINT", srid=4326))
    row = (
        await db.execute(
            select(
                Hospital,
                ST_Y(geom_expr).label("latitude"),
                ST_X(geom_expr).label("longitude"),
            ).where(Hospital.id == payload.hospital_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hospital '{payload.hospital_id}' not found.",
        )
    hospital: Hospital = row.Hospital
    if not hospital.verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital is not verified yet.",
        )

    user_row = (
        await db.scalars(
            select(HospitalUser).where(HospitalUser.email == payload.email)
        )
    ).one_or_none()
    if user_row is not None and user_row.hospital_id != hospital.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{payload.email}' belongs to a different hospital.",
        )
    if user_row is None:
        user_row = HospitalUser(
            hospital_id=hospital.id,
            email=payload.email,
            role=HospitalUserRole.ADMIN,
            keycloak_sub=f"local-hosp-{uuid4().hex[:12]}",
        )
        db.add(user_row)
        await db.commit()
        await db.refresh(user_row)

    roles = (
        [UserRole.HOSPITAL_ADMIN.value, UserRole.HOSPITAL_STAFF.value]
        if user_row.role == HospitalUserRole.ADMIN
        else [UserRole.HOSPITAL_STAFF.value]
    )
    hospital_out = HospitalOut(
        id=hospital.id,
        name=hospital.name,
        registration_no=hospital.registration_no,
        address=hospital.address,
        verified=hospital.verified,
        contact=hospital.contact,
        latitude=float(row.latitude),
        longitude=float(row.longitude),
        created_at=hospital.created_at,
    )
    return _issue_hospital_session_response(
        hospital_out=hospital_out,
        sub=user_row.keycloak_sub,
        email=user_row.email,
        roles=roles,
        settings=settings,
    )


@router.get("", response_model=list[HospitalOut])
async def list_hospitals(
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    verified_only: bool = False,
) -> list[HospitalOut]:
    """Return registered hospitals with WGS84 coordinates ordered by name."""
    return await _fetch_hospitals_out(db, verified_only=verified_only)


@router.get("/nearby", response_model=list[HospitalNearbyOut])
async def list_nearby_hospitals(
    db: Annotated[AsyncSession, Depends(get_db)],
    _user: Annotated[
        AuthenticatedUser,
        Depends(
            require_access(
                roles=(
                    UserRole.HOSPITAL_ADMIN,
                    UserRole.HOSPITAL_STAFF,
                    UserRole.EXTERNAL_HIS,
                ),
                scopes=(
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    lat: Annotated[float, Query(ge=-90.0, le=90.0)],
    lon: Annotated[float, Query(ge=-180.0, le=180.0)],
    radius_km: Annotated[float, Query(gt=0.0, le=500.0)] = 10.0,
    verified_only: bool = False,
) -> list[HospitalNearbyOut]:
    """Return hospitals within `radius_km` of `(lat, lon)` ordered by distance."""
    results = await find_hospitals_within_km(
        db,
        latitude=lat,
        longitude=lon,
        radius_km=radius_km,
        verified_only=verified_only,
    )
    return [
        HospitalNearbyOut(
            id=item.hospital.id,
            name=item.hospital.name,
            registration_no=item.hospital.registration_no,
            address=item.hospital.address,
            verified=item.hospital.verified,
            contact=item.hospital.contact,
            latitude=item.latitude,
            longitude=item.longitude,
            created_at=item.hospital.created_at,
            distance_km=item.distance_km,
        )
        for item in results
    ]


def _require_hospital_actor(user: AuthenticatedUser) -> UUID:
    """Extract and enforce the authenticated caller's hospital_id claim."""
    if user.hospital_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hospital identity claim missing from token.",
        )
    return user.hospital_id


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes to UTC for comparisons."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _to_hospital_link_out(
    link: PatientLinkRequest,
    *,
    hospital_name: str,
    patient_uid: str,
    patient_name: str | None,
) -> PatientLinkRequestOut:
    """Reveal linked patient identity only once confirmation is granted."""
    is_confirmed = link.status == LinkRequestStatus.CONFIRMED
    return PatientLinkRequestOut(
        id=link.id,
        hospital_id=link.hospital_id,
        hospital_name=hospital_name,
        patient_uid=patient_uid,
        status=link.status,
        patient_id=link.patient_id if is_confirmed else None,
        patient_name=patient_name if is_confirmed else None,
        consent_id=link.consent_id if is_confirmed else None,
        created_at=link.created_at,
        expires_at=link.expires_at,
        responded_at=link.responded_at,
    )


@router.post(
    "/patients/link-request",
    response_model=PatientLinkRequestOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_patient_link_request(
    payload: HospitalLinkRequestPayload,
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
                    SmartScope.HOSPITAL_REQUEST_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> PatientLinkRequestOut:
    """Initiate or reuse a hospital-to-patient link confirmation via 10-digit patient UID."""
    hospital_id = _require_hospital_actor(user)
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None:
        raise HTTPException(status_code=404, detail="Hospital not found.")

    patient = (
        await db.scalars(select(Patient).where(Patient.uid == payload.patient_uid))
    ).one_or_none()
    if patient is None:
        raise HTTPException(
            status_code=404,
            detail=f"No patient found with 10-digit UID {payload.patient_uid}.",
        )

    now = datetime.now(UTC)

    # If this hospital already holds active DPDP consent for this patient, return a confirmed link.
    active_consent = (
        await db.scalars(
            select(PatientConsent)
            .where(
                PatientConsent.patient_id == patient.id,
                PatientConsent.hospital_id == hospital_id,
                PatientConsent.status == ConsentStatus.GRANTED,
                PatientConsent.revoked_at.is_(None),
                PatientConsent.expires_at > now,
            )
            .order_by(PatientConsent.granted_at.desc())
        )
    ).first()
    if active_consent is not None:
        existing_confirmed = (
            await db.scalars(
                select(PatientLinkRequest)
                .where(
                    PatientLinkRequest.hospital_id == hospital_id,
                    PatientLinkRequest.patient_id == patient.id,
                    PatientLinkRequest.status == LinkRequestStatus.CONFIRMED,
                )
                .order_by(PatientLinkRequest.created_at.desc())
            )
        ).first()
        if existing_confirmed is not None:
            return _to_hospital_link_out(
                existing_confirmed,
                hospital_name=hospital.name,
                patient_uid=patient.uid,
                patient_name=patient.name,
            )

        confirmed_link = PatientLinkRequest(
            hospital_id=hospital_id,
            patient_id=patient.id,
            requested_by_sub=user.sub,
            status=LinkRequestStatus.CONFIRMED,
            consent_id=active_consent.id,
            expires_at=active_consent.expires_at,
            responded_at=now,
        )
        db.add(confirmed_link)
        await db.commit()
        await db.refresh(confirmed_link)
        return _to_hospital_link_out(
            confirmed_link,
            hospital_name=hospital.name,
            patient_uid=patient.uid,
            patient_name=patient.name,
        )

    # Reuse an unexpired pending link request for the same hospital & patient.
    existing_pending = (
        await db.scalars(
            select(PatientLinkRequest)
            .where(
                PatientLinkRequest.hospital_id == hospital_id,
                PatientLinkRequest.patient_id == patient.id,
                PatientLinkRequest.status == LinkRequestStatus.PENDING,
                PatientLinkRequest.expires_at > now,
            )
            .order_by(PatientLinkRequest.created_at.desc())
        )
    ).first()
    if existing_pending is not None:
        return _to_hospital_link_out(
            existing_pending,
            hospital_name=hospital.name,
            patient_uid=patient.uid,
            patient_name=patient.name,
        )

    link = PatientLinkRequest(
        hospital_id=hospital_id,
        patient_id=patient.id,
        requested_by_sub=user.sub,
        status=LinkRequestStatus.PENDING,
        expires_at=now + timedelta(minutes=15),
    )
    db.add(link)
    await db.flush()

    await record_audit_event(
        db,
        entity_type="patient_link",
        entity_id=link.id,
        event_type="link_requested",
        payload={
            "hospital_id": str(hospital_id),
            "patient_id": str(patient.id),
            "patient_uid": patient.uid,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    await db.refresh(link)

    return _to_hospital_link_out(
        link,
        hospital_name=hospital.name,
        patient_uid=patient.uid,
        patient_name=patient.name,
    )


@router.get("/patients/links/{link_id}", response_model=PatientLinkRequestOut)
async def get_patient_link_status(
    link_id: UUID,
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
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> PatientLinkRequestOut:
    """Poll confirmation status for a hospital-initiated patient link request."""
    hospital_id = _require_hospital_actor(user)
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
    if link.hospital_id != hospital_id:
        raise HTTPException(status_code=403, detail="Forbidden: link belongs to another hospital.")

    now = datetime.now(UTC)
    if link.status == LinkRequestStatus.PENDING and _as_utc(link.expires_at) <= now:
        link.status = LinkRequestStatus.EXPIRED
        await db.commit()
        await db.refresh(link)

    return _to_hospital_link_out(
        link,
        hospital_name=row.hospital_name,
        patient_uid=row.patient_uid,
        patient_name=row.patient_name,
    )


@router.get("/patients/{patient_id}/reports", response_model=list[PatientReportOut])
async def list_linked_patient_reports(
    patient_id: UUID,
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
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> list[PatientReportOut]:
    """List medical reports for a patient who has granted active link consent."""
    hospital_id = _require_hospital_actor(user)
    await require_valid_consent_for_hospital(
        db,
        patient_id=patient_id,
        hospital_id=hospital_id,
        actor_sub=user.sub,
        resource_ref=f"GET /api/v1/hospitals/patients/{patient_id}/reports",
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


async def _create_hospital_report_record(
    *,
    db: AsyncSession,
    patient_id: UUID,
    hospital: Hospital,
    actor_sub: str,
    fhir_resource_type: str,
    title: str,
    summary: str,
    report_date: datetime,
    raw_bytes: bytes,
    content_type: str,
    original_filename: str,
    report_id: UUID,
    s3_bucket: str = "medilink-reports-ap-south-1",
    s3_object_key: str | None = None,
    s3_region: str = "ap-south-1",
    encrypted_dek_b64: str | None = None,
    kms_key_id: str | None = None,
    encryption_alg: str = "AES-256-GCM",
    nonce_b64: str | None = None,
    sha256_hex: str | None = None,
) -> PatientReportOut:
    """Persist PatientReport, FHIR R4 DocumentReference, and AuditEvent uniformly."""
    resolved_sha = sha256_hex or hashlib.sha256(raw_bytes).hexdigest()
    sha256_b64 = base64.b64encode(bytes.fromhex(resolved_sha)).decode("ascii")
    resolved_key = s3_object_key or f"patients/{patient_id}/{report_id}/{original_filename}"
    doc_ref_id = uuid4()

    report = PatientReport(
        id=report_id,
        patient_id=patient_id,
        hospital_id=hospital.id,
        fhir_resource_type=fhir_resource_type,
        title=title,
        summary=summary,
        report_date=report_date,
        s3_bucket=s3_bucket,
        s3_object_key=resolved_key,
        s3_region=s3_region,
        sha256_hash=resolved_sha,
        encrypted_dek_b64=encrypted_dek_b64,
        kms_key_id=kms_key_id,
        encryption_alg=encryption_alg,
        nonce_b64=nonce_b64,
        content_type=content_type,
        original_filename=original_filename,
        file_size_bytes=len(raw_bytes),
    )
    db.add(report)
    await db.flush()

    doc_ref = FhirDocumentReference.model_validate(
        {
            "resourceType": "DocumentReference",
            "id": str(doc_ref_id),
            "status": "current",
            "type": {"text": report.title},
            "subject": {"reference": f"Patient/{patient_id}"},
            "date": report_date.isoformat(),
            "description": report.summary,
            "content": [
                {
                    "attachment": {
                        "contentType": content_type,
                        "url": f"s3://{s3_bucket}/{resolved_key}",
                        "size": len(raw_bytes),
                        "hash": sha256_b64,
                        "title": original_filename,
                    }
                }
            ],
        }
    )
    db.add(
        FhirResource(
            id=doc_ref_id,
            resource_type="DocumentReference",
            fhir_id=str(doc_ref_id),
            patient_id=patient_id,
            hospital_id=hospital.id,
            report_id=report.id,
            status="current",
            code=report.fhir_resource_type,
            category="hospital-clinical-report",
            effective_at=report_date,
            resource_json=doc_ref.model_dump(mode="json", exclude_none=True),
        )
    )

    await record_audit_event(
        db,
        entity_type="report",
        entity_id=report.id,
        event_type="report_created",
        payload={
            "patient_id": str(patient_id),
            "hospital_id": str(hospital.id),
            "fhir_resource_type": report.fhir_resource_type,
            "fhir_document_reference_id": str(doc_ref_id),
            "original_filename": original_filename,
            "sha256_hash": resolved_sha,
            "actor_sub": actor_sub,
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
        content_type=report.content_type,
        original_filename=report.original_filename,
        file_size_bytes=report.file_size_bytes,
    )


@router.post(
    "/patients/{patient_id}/reports",
    response_model=PatientReportOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_linked_patient_report(
    patient_id: UUID,
    payload: HospitalAddReportPayload,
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
                    SmartScope.HOSPITAL_REQUEST_WRITE.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
) -> PatientReportOut:
    """Create a clinical report and FHIR DocumentReference for a consented patient."""
    hospital_id = _require_hospital_actor(user)
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None:
        raise HTTPException(status_code=404, detail="Hospital not found.")

    patient = await db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    await require_valid_consent_for_hospital(
        db,
        patient_id=patient_id,
        hospital_id=hospital_id,
        actor_sub=user.sub,
        resource_ref=f"POST /api/v1/hospitals/patients/{patient_id}/reports",
    )

    now = datetime.now(UTC)
    report_date = _as_utc(payload.report_date) if payload.report_date is not None else now
    report_id = uuid4()

    canonical_body = json.dumps(
        {
            "report_id": str(report_id),
            "patient_id": str(patient_id),
            "hospital_id": str(hospital_id),
            "fhir_resource_type": payload.fhir_resource_type.strip(),
            "title": payload.title.strip(),
            "summary": payload.summary.strip(),
            "report_date": report_date.isoformat(),
        },
        sort_keys=True,
    ).encode("utf-8")

    return await _create_hospital_report_record(
        db=db,
        patient_id=patient_id,
        hospital=hospital,
        actor_sub=user.sub,
        fhir_resource_type=payload.fhir_resource_type.strip(),
        title=payload.title.strip(),
        summary=payload.summary.strip(),
        report_date=report_date,
        raw_bytes=canonical_body,
        content_type="application/json",
        original_filename="clinical-note.json",
        report_id=report_id,
    )


@router.post(
    "/patients/{patient_id}/reports/upload",
    response_model=PatientReportOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_linked_patient_report_file(
    patient_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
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
                    SmartScope.HOSPITAL_REQUEST_WRITE.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
                    SmartScope.SYSTEM_ALL_WRITE.value,
                ),
            )
        ),
    ],
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str, Form(min_length=2, max_length=255)],
    summary: Annotated[str, Form(min_length=2, max_length=4000)],
    fhir_resource_type: Annotated[str, Form(min_length=2, max_length=64)] = "DocumentReference",
) -> PatientReportOut:
    """Attach a patient medical record file (drag-and-drop) under active DPDP consent."""
    hospital_id = _require_hospital_actor(user)
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None:
        raise HTTPException(status_code=404, detail="Hospital not found.")

    patient = await db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found.")

    await require_valid_consent_for_hospital(
        db,
        patient_id=patient_id,
        hospital_id=hospital_id,
        actor_sub=user.sub,
        resource_ref=f"POST /api/v1/hospitals/patients/{patient_id}/reports/upload",
    )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Attached medical record file cannot be empty.")
    if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Attached file exceeds 20 MiB limit.")

    report_id = uuid4()
    safe_filename, content_type = validate_pdf_or_image(file.filename, file.content_type)
    report_date = datetime.now(UTC)

    use_cloud_storage = settings.APP_ENV == "production" or bool(
        settings.AWS_ENDPOINT_URL or settings.AWS_ENDPOINT_URL_S3
    )
    if use_cloud_storage:
        try:
            upload_res = storage.encrypt_and_upload(
                report_id=report_id,
                patient_id=patient_id,
                plaintext_bytes=raw_bytes,
                content_type=content_type,
                filename=safe_filename,
            )
            return await _create_hospital_report_record(
                db=db,
                patient_id=patient_id,
                hospital=hospital,
                actor_sub=user.sub,
                fhir_resource_type=fhir_resource_type.strip(),
                title=title.strip(),
                summary=summary.strip(),
                report_date=report_date,
                raw_bytes=raw_bytes,
                content_type=content_type,
                original_filename=safe_filename,
                report_id=report_id,
                s3_bucket=upload_res.s3_bucket,
                s3_object_key=upload_res.s3_object_key,
                s3_region=upload_res.s3_region,
                encrypted_dek_b64=upload_res.encrypted_dek_b64,
                kms_key_id=upload_res.kms_key_id,
                encryption_alg=upload_res.encryption_alg,
                nonce_b64=upload_res.nonce_b64,
                sha256_hex=upload_res.sha256_hash,
            )
        except (BotoCoreError, ConnectionError, OSError):
            if settings.APP_ENV == "production":
                raise

    persist_local_report_file(
        patient_id=patient_id,
        report_id=report_id,
        filename=safe_filename,
        raw_bytes=raw_bytes,
    )

    return await _create_hospital_report_record(
        db=db,
        patient_id=patient_id,
        hospital=hospital,
        actor_sub=user.sub,
        fhir_resource_type=fhir_resource_type.strip(),
        title=title.strip(),
        summary=summary.strip(),
        report_date=report_date,
        raw_bytes=raw_bytes,
        content_type=content_type,
        original_filename=safe_filename,
        report_id=report_id,
        s3_bucket="local-dev-reports-ap-south-1",
        s3_object_key=f"patients/{patient_id}/{report_id}/{safe_filename}",
        s3_region="ap-south-1",
    )


@router.get("/patients/{patient_id}/reports/{report_id}/file")
async def download_linked_patient_report_file(
    patient_id: UUID,
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[EncryptedReportStorageService, Depends(get_report_storage_service)],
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
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
                    SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
) -> Response:
    """Download or preview an attached patient medical record under active DPDP consent."""
    hospital_id = _require_hospital_actor(user)
    await require_valid_consent_for_hospital(
        db,
        patient_id=patient_id,
        hospital_id=hospital_id,
        actor_sub=user.sub,
        resource_ref=f"GET /api/v1/hospitals/patients/{patient_id}/reports/{report_id}/file",
    )

    report = await db.get(PatientReport, report_id)
    if report is None or report.patient_id != patient_id:
        raise HTTPException(status_code=404, detail="Medical report not found.")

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


@router.get("/consents", response_model=list[HospitalConsentOut])
async def list_hospital_consents(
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
                    SmartScope.HOSPITAL_REQUEST_READ.value,
                    SmartScope.SYSTEM_ALL_READ.value,
                ),
            )
        ),
    ],
    patient_uid: Annotated[str | None, Query(pattern=r"^\d{10}$")] = None,
) -> list[HospitalConsentOut]:
    """List DPDP consent grants issued to the authenticated hospital."""
    hospital_id = _require_hospital_actor(user)
    stmt = (
        select(
            PatientConsent,
            Hospital.name.label("hospital_name"),
            Patient.uid.label("patient_uid"),
            Patient.name.label("patient_name"),
        )
        .join(Hospital, Hospital.id == PatientConsent.hospital_id)
        .join(Patient, Patient.id == PatientConsent.patient_id)
        .where(PatientConsent.hospital_id == hospital_id)
        .order_by(PatientConsent.granted_at.desc())
    )
    if patient_uid:
        stmt = stmt.where(Patient.uid == patient_uid)

    rows = (await db.execute(stmt)).all()
    now = datetime.now(UTC)
    result: list[HospitalConsentOut] = []
    for row in rows:
        consent = row.PatientConsent
        is_active = (
            consent.status == ConsentStatus.GRANTED
            and consent.revoked_at is None
            and _as_utc(consent.expires_at) > now
        )
        result.append(
            HospitalConsentOut(
                id=consent.id,
                patient_id=consent.patient_id,
                patient_uid=row.patient_uid if is_active else None,
                patient_name=row.patient_name if is_active else None,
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
        )
    return result
