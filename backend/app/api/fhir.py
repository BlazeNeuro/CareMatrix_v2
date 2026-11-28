"""HL7 FHIR R4 endpoints (Patient, Observation, DiagnosticReport, DocumentReference)."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fhir.resources.R4B.bundle import Bundle
from fhir.resources.R4B.diagnosticreport import DiagnosticReport as FhirDiagnosticReport
from fhir.resources.R4B.documentreference import DocumentReference as FhirDocumentReference
from fhir.resources.R4B.observation import Observation as FhirObservation
from fhir.resources.R4B.patient import Patient as FhirPatient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.scopes import SmartScope
from app.core.security import (
    AuthenticatedUser,
    UserRole,
    get_current_user,
    require_access,
)
from app.models.fhir_resource import FhirResource
from app.models.patient import Patient
from app.models.patient_consent import ConsentStatus, PatientConsent
from app.services.audit import record_audit_event
from app.services.consent import (
    authorize_patient_record_access,
    require_valid_consent_for_hospital,
)

router = APIRouter()

FhirResourceName = Literal["Patient", "Observation", "DiagnosticReport", "DocumentReference"]

_FHIR_MODEL_MAP: dict[str, type[Any]] = {
    "Patient": FhirPatient,
    "Observation": FhirObservation,
    "DiagnosticReport": FhirDiagnosticReport,
    "DocumentReference": FhirDocumentReference,
}

_READ_SCOPES: dict[str, tuple[str, ...]] = {
    "Patient": (SmartScope.PATIENT_PATIENT_READ.value, SmartScope.SYSTEM_ALL_READ.value),
    "Observation": (SmartScope.PATIENT_OBSERVATION_READ.value, SmartScope.SYSTEM_ALL_READ.value),
    "DiagnosticReport": (
        SmartScope.PATIENT_DIAGNOSTIC_REPORT_READ.value,
        SmartScope.SYSTEM_ALL_READ.value,
    ),
    "DocumentReference": (
        SmartScope.PATIENT_DOCUMENT_REFERENCE_READ.value,
        SmartScope.SYSTEM_ALL_READ.value,
    ),
}

_WRITE_SCOPES: dict[str, tuple[str, ...]] = {
    "Patient": (SmartScope.PATIENT_PATIENT_WRITE.value, SmartScope.SYSTEM_ALL_WRITE.value),
    "Observation": (SmartScope.PATIENT_OBSERVATION_WRITE.value, SmartScope.SYSTEM_ALL_WRITE.value),
    "DiagnosticReport": (
        SmartScope.PATIENT_DIAGNOSTIC_REPORT_WRITE.value,
        SmartScope.SYSTEM_ALL_WRITE.value,
    ),
    "DocumentReference": (
        SmartScope.PATIENT_DOCUMENT_REFERENCE_WRITE.value,
        SmartScope.SYSTEM_ALL_WRITE.value,
    ),
}

_FHIR_ROLES = (
    UserRole.PATIENT,
    UserRole.HOSPITAL_ADMIN,
    UserRole.HOSPITAL_STAFF,
    UserRole.EXTERNAL_HIS,
)


def _fhir_response(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    """Return FHIR JSON response using canonical `application/fhir+json` content type."""
    return JSONResponse(
        content=payload,
        status_code=status_code,
        media_type="application/fhir+json",
    )


def _parse_patient_reference(ref: str | None) -> UUID | None:
    """Extract UUID from `'Patient/<uuid>'` or raw `<uuid>` reference string."""
    if not ref:
        return None
    candidate = ref.strip().split("/")[-1]
    try:
        return UUID(candidate)
    except ValueError:
        return None


def _extract_code(resource_dict: dict[str, Any]) -> str | None:
    """Extract primary LOINC/SNOMED/type code from a validated FHIR R4 resource dict."""
    code_obj = resource_dict.get("code") or resource_dict.get("type")
    if isinstance(code_obj, dict):
        codings = code_obj.get("coding") or []
        if codings and isinstance(codings[0], dict) and codings[0].get("code"):
            return str(codings[0]["code"])
        if code_obj.get("text"):
            return str(code_obj["text"])
    return None


def _extract_category(resource_dict: dict[str, Any]) -> str | None:
    """Extract first category coding or text value for indexed FHIR searching."""
    cats = resource_dict.get("category")
    if isinstance(cats, list) and cats:
        first = cats[0]
    elif isinstance(cats, dict):
        first = cats
    else:
        return None
    if isinstance(first, dict):
        codings = first.get("coding") or []
        if codings and isinstance(codings[0], dict) and codings[0].get("code"):
            return str(codings[0]["code"])
        if first.get("text"):
            return str(first["text"])
    return None


def _extract_effective_dt(resource_dict: dict[str, Any]) -> datetime | None:
    """Extract effectiveDateTime / issued / date timestamp if present."""
    for key in ("effectiveDateTime", "issued", "date"):
        val = resource_dict.get(key)
        if isinstance(val, str) and val:
            try:
                dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
            except ValueError:
                continue
    return None


def _validate_fhir_payload(resource_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Strictly validate incoming JSON against `fhir.resources.R4B` model."""
    model_cls = _FHIR_MODEL_MAP[resource_type]
    if payload.get("resourceType") and payload["resourceType"] != resource_type:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Payload resourceType '{payload['resourceType']}' does not match "
                f"endpoint resource '{resource_type}'."
            ),
        )
    normalized = {**payload, "resourceType": resource_type}
    try:
        validated = model_cls.model_validate(normalized)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    return validated.model_dump(mode="json", exclude_none=True)


async def _authorize_fhir_endpoint(
    request: Request,
    user: AuthenticatedUser,
    resource_type: str,
    access: Literal["read", "write"],
    db: AsyncSession,
) -> AuthenticatedUser:
    """Enforce role + SMART on FHIR scope dynamically per FHIR resource type."""
    required_scopes = (
        _READ_SCOPES[resource_type] if access == "read" else _WRITE_SCOPES[resource_type]
    )
    enforcer = require_access(roles=_FHIR_ROLES, scopes=required_scopes)
    return await enforcer(request=request, user=user, db=db)


@router.post("/{resource_type}", status_code=201)
async def create_fhir_resource(
    resource_type: FhirResourceName,
    payload: dict[str, Any],
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> JSONResponse:
    """Validate and create a FHIR R4 Patient/Observation/DiagnosticReport/DocumentReference."""
    user = await _authorize_fhir_endpoint(request, current_user, resource_type, "write", db)
    fhir_dict = _validate_fhir_payload(resource_type, payload)

    if resource_type == "Patient":
        patient_id = _parse_patient_reference(fhir_dict.get("id"))
        existing = await db.get(Patient, patient_id) if patient_id else None

        if existing is None:
            names = fhir_dict.get("name") or []
            display_name = "MediLink Patient"
            if names and isinstance(names[0], dict):
                display_name = names[0].get("text") or " ".join(
                    filter(
                        None,
                        [
                            " ".join(names[0].get("given") or []),
                            names[0].get("family") or "",
                        ],
                    )
                ).strip() or display_name

            phone = f"+9100{uuid4().int % 100000000:08d}"
            for item in fhir_dict.get("telecom") or []:
                if isinstance(item, dict) and item.get("system") == "phone" and item.get("value"):
                    phone = str(item["value"])[:32]
                    break

            abha_id = None
            for ident in fhir_dict.get("identifier") or []:
                if isinstance(ident, dict) and ident.get("value"):
                    abha_id = str(ident["value"])[:64]
                    break

            patient_row = Patient(
                id=patient_id or uuid4(),
                name=display_name[:255],
                phone=phone,
                abha_id=abha_id,
                keycloak_sub=user.sub,
            )
            db.add(patient_row)
            await db.flush()
            resolved_patient_id = patient_row.id
        else:
            resolved_patient_id = existing.id

        fhir_dict["id"] = str(resolved_patient_id)
        fhir_dict = _validate_fhir_payload("Patient", fhir_dict)
        fhir_id = str(resolved_patient_id)
        hospital_id = user.hospital_id
    else:
        subject_ref = (fhir_dict.get("subject") or {}).get("reference")
        resolved_patient_id = _parse_patient_reference(subject_ref)
        if resolved_patient_id is None:
            raise HTTPException(
                status_code=422,
                detail="FHIR resource must set subject.reference to 'Patient/<uuid>'.",
            )
        patient_row = await db.get(Patient, resolved_patient_id)
        if patient_row is None:
            raise HTTPException(
                status_code=404,
                detail=f"Referenced Patient '{resolved_patient_id}' not found.",
            )

        if UserRole.PATIENT in user.roles:
            if user.patient_id is not None and user.patient_id != resolved_patient_id:
                raise HTTPException(
                    status_code=403,
                    detail="Patients can only create FHIR resources for themselves.",
                )
            hospital_id = None
        else:
            if user.hospital_id is None:
                raise HTTPException(
                    status_code=403,
                    detail="Hospital token requires 'hospital_id' claim.",
                )
            await require_valid_consent_for_hospital(
                db,
                patient_id=resolved_patient_id,
                hospital_id=user.hospital_id,
                actor_sub=user.sub,
                resource_ref=f"POST /fhir/{resource_type}",
            )
            hospital_id = user.hospital_id

        fhir_id = str(fhir_dict.get("id") or uuid4())
        fhir_dict["id"] = fhir_id
        fhir_dict = _validate_fhir_payload(resource_type, fhir_dict)

    row = FhirResource(
        resource_type=resource_type,
        fhir_id=fhir_id,
        patient_id=resolved_patient_id,
        hospital_id=hospital_id,
        status=str(fhir_dict.get("status")) if fhir_dict.get("status") else None,
        code=_extract_code(fhir_dict),
        category=_extract_category(fhir_dict),
        effective_at=_extract_effective_dt(fhir_dict),
        resource_json=fhir_dict,
    )
    db.add(row)
    await db.flush()

    await record_audit_event(
        db,
        entity_type="fhir_resource",
        entity_id=row.id,
        event_type="fhir_resource_created",
        payload={
            "resource_type": resource_type,
            "fhir_id": fhir_id,
            "patient_id": str(resolved_patient_id),
            "hospital_id": str(hospital_id) if hospital_id else None,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    return _fhir_response(fhir_dict, status_code=201)


@router.get("/{resource_type}/{fhir_id}")
async def read_fhir_resource(
    resource_type: FhirResourceName,
    fhir_id: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> JSONResponse:
    """Read a single FHIR R4 resource enforcing DPDP consent and writing an access audit log."""
    user = await _authorize_fhir_endpoint(request, current_user, resource_type, "read", db)

    row = (
        await db.scalars(
            select(FhirResource).where(
                FhirResource.resource_type == resource_type,
                FhirResource.fhir_id == fhir_id,
            )
        )
    ).one_or_none()
    if row is None or row.patient_id is None:
        raise HTTPException(status_code=404, detail=f"{resource_type}/{fhir_id} not found.")

    await authorize_patient_record_access(
        db,
        user=user,
        patient_id=row.patient_id,
        resource_ref=f"GET /fhir/{resource_type}/{fhir_id}",
        entity_type="fhir_access",
        entity_id=row.id,
        extra_audit_payload={"resource_type": resource_type, "fhir_id": fhir_id},
    )
    return _fhir_response(row.resource_json, status_code=200)


@router.get("/{resource_type}")
async def search_fhir_resources(
    resource_type: FhirResourceName,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    patient: str | None = None,
    code: str | None = None,
    status: str | None = None,
    category: str | None = None,
    count: Annotated[int, Query(alias="_count", ge=1, le=100)] = 20,
) -> JSONResponse:
    """Search FHIR R4 resources returning a validated Bundle with consent filtering + audit."""
    user = await _authorize_fhir_endpoint(request, current_user, resource_type, "read", db)
    requested_patient_id = _parse_patient_reference(patient) if patient else None
    if patient and requested_patient_id is None:
        raise HTTPException(status_code=422, detail="Invalid 'patient' search parameter.")

    stmt = select(FhirResource).where(FhirResource.resource_type == resource_type)

    if UserRole.PATIENT in user.roles:
        if requested_patient_id is not None and user.patient_id is not None:
            if requested_patient_id != user.patient_id:
                raise HTTPException(
                    status_code=403,
                    detail="Patients may only search their own FHIR resources.",
                )
        target_pid = requested_patient_id or user.patient_id
        if target_pid is None:
            raise HTTPException(status_code=403, detail="Patient token missing patient_id.")
        stmt = stmt.where(FhirResource.patient_id == target_pid)
        audited_patient_ids: list[UUID] = [target_pid]
    else:
        if user.hospital_id is None:
            raise HTTPException(
                status_code=403,
                detail="Hospital or HIS token missing 'hospital_id' claim.",
            )
        if requested_patient_id is not None:
            await require_valid_consent_for_hospital(
                db,
                patient_id=requested_patient_id,
                hospital_id=user.hospital_id,
                actor_sub=user.sub,
                resource_ref=f"GET /fhir/{resource_type}?patient={requested_patient_id}",
            )
            stmt = stmt.where(FhirResource.patient_id == requested_patient_id)
            audited_patient_ids = [requested_patient_id]
        else:
            now = datetime.now(UTC)
            consented_pids = list(
                (
                    await db.scalars(
                        select(PatientConsent.patient_id).where(
                            PatientConsent.hospital_id == user.hospital_id,
                            PatientConsent.status == ConsentStatus.GRANTED,
                            PatientConsent.revoked_at.is_(None),
                            PatientConsent.expires_at > now,
                        )
                    )
                ).all()
            )
            if not consented_pids:
                bundle = Bundle.model_validate(
                    {"resourceType": "Bundle", "type": "searchset", "total": 0, "entry": []}
                )
                return _fhir_response(bundle.model_dump(mode="json", exclude_none=True))
            stmt = stmt.where(FhirResource.patient_id.in_(consented_pids))
            audited_patient_ids = consented_pids

    if code:
        stmt = stmt.where(FhirResource.code == code)
    if status:
        stmt = stmt.where(FhirResource.status == status)
    if category:
        stmt = stmt.where(FhirResource.category == category)

    rows = (
        await db.scalars(stmt.order_by(FhirResource.created_at.desc()).limit(count))
    ).all()

    base_url = str(request.base_url).rstrip("/")
    entries = [
        {
            "fullUrl": f"{base_url}/api/v1/fhir/{resource_type}/{row.fhir_id}",
            "resource": row.resource_json,
        }
        for row in rows
    ]
    bundle = Bundle.model_validate(
        {
            "resourceType": "Bundle",
            "type": "searchset",
            "total": len(entries),
            "entry": entries,
        }
    )

    await record_audit_event(
        db,
        entity_type="fhir_access",
        entity_id=audited_patient_ids[0],
        event_type="fhir_search_accessed",
        payload={
            "resource_type": resource_type,
            "result_count": len(entries),
            "hospital_id": str(user.hospital_id) if user.hospital_id else None,
            "actor_sub": user.sub,
        },
    )
    await db.commit()
    return _fhir_response(bundle.model_dump(mode="json", exclude_none=True))
