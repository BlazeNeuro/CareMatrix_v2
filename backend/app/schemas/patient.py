"""Pydantic schemas for patient-facing mobile API endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.patient_consent import ConsentStatus
from app.models.patient_link_request import LinkRequestStatus
from app.models.request import RequestStatus, RequestUrgency, ResourceType


class PatientOtpAuthPayload(BaseModel):
    """Placeholder phone OTP sign-in/registration payload."""

    phone: str = Field(min_length=8, max_length=32)
    otp: str = Field(min_length=4, max_length=8)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    abha_id: str | None = Field(default=None, max_length=64)


class PatientProfileOut(BaseModel):
    """Authenticated patient profile summary."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    uid: str
    name: str
    phone: str
    abha_id: str | None
    keycloak_sub: str
    access_token: str | None = None


class PatientAcceptedHospitalOut(BaseModel):
    """Accepted hospital response enriched with PostGIS distance, ETA, and notes."""

    response_id: UUID
    hospital_id: UUID
    hospital_name: str
    hospital_address: str
    hospital_contact: str
    distance_km: float
    eta_minutes: int | None
    note: str | None
    responded_at: datetime
    is_chosen: bool = False


class PatientRequestResponsesOut(BaseModel):
    """Active request details and accepting hospitals visible to the patient."""

    request_id: UUID
    requesting_hospital_name: str
    resource_type: ResourceType
    resource_name: str
    quantity: int
    urgency: RequestUrgency
    status: RequestStatus
    current_radius_km: float
    chosen_hospital_id: UUID | None = None
    accepted_hospitals: list[PatientAcceptedHospitalOut]


class ChooseHospitalPayload(BaseModel):
    """Payload for a patient to choose one accepting hospital."""

    patient_id: UUID
    hospital_id: UUID


class ChooseHospitalResultOut(BaseModel):
    """Result after patient selects an accepting hospital and grants DPDP consent."""

    request_id: UUID
    patient_id: UUID
    chosen_hospital_id: UUID
    chosen_hospital_name: str
    consent_id: UUID
    chosen_at: datetime


class CreatePatientReportPayload(BaseModel):
    """External HIS / hospital EMR payload registering encrypted S3 report metadata."""

    patient_id: UUID
    hospital_id: UUID
    fhir_resource_type: str = Field(default="DiagnosticReport", min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=255)
    summary: str = Field(min_length=2, max_length=4000)
    report_date: datetime
    s3_bucket: str = Field(default="medilink-reports-ap-south-1", min_length=3, max_length=255)
    s3_object_key: str = Field(min_length=5, max_length=512)
    s3_region: Literal["ap-south-1", "ap-south-2", "ap-southeast-1"] = "ap-south-1"
    sha256_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")


class PatientReportOut(BaseModel):
    """Read-only HL7 FHIR R4 report metadata & clinical summary."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    patient_id: UUID
    hospital_id: UUID
    hospital_name: str
    fhir_resource_type: str
    title: str
    summary: str
    report_date: datetime
    s3_region: str
    sha256_hash: str
    content_type: str | None = None
    original_filename: str | None = None
    file_size_bytes: int | None = None


class EncryptedReportOut(PatientReportOut):
    """Extended encrypted report metadata including S3 & KMS envelope details."""

    s3_bucket: str
    s3_object_key: str
    encryption_alg: str
    kms_key_id: str | None = None
    content_type: str
    original_filename: str | None = None
    file_size_bytes: int | None = None
    chain_tx_hash: str | None = None
    fhir_document_reference_id: UUID | None = None


class ReportIntegrityOut(BaseModel):
    """Result of recomputing encrypted S3 report SHA-256 against DB/on-chain hash."""

    report_id: UUID
    patient_id: UUID
    hospital_id: UUID
    s3_bucket: str
    s3_object_key: str
    s3_region: str
    integrity_verified: bool
    stored_sha256: str
    recomputed_sha256: str
    on_chain_sha256: str | None = None
    chain_tx_hash: str | None = None
    gcm_tag_valid: bool
    detail: str
    checked_at: datetime


class GrantConsentPayload(BaseModel):
    """Explicit DPDP consent grant from a patient to a specific hospital."""

    patient_id: UUID
    hospital_id: UUID
    purpose: str = Field(min_length=2, max_length=64)
    scope: str = Field(
        default="fhir:Patient,Observation,DiagnosticReport,DocumentReference",
        min_length=2,
        max_length=255,
    )
    expires_at: datetime | None = None
    expires_in_hours: int = Field(default=72, ge=1, le=8760)
    request_id: UUID | None = None


class PatientConsentOut(BaseModel):
    """DPDP consent grant visible on the patient's consent management screen."""

    id: UUID
    patient_id: UUID
    hospital_id: UUID
    hospital_name: str
    request_id: UUID | None
    purpose: str
    scope: str
    status: ConsentStatus
    granted_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None


class HospitalLinkRequestPayload(BaseModel):
    """Hospital staff payload to link a patient by their 10-digit UID."""

    patient_uid: str = Field(pattern=r"^\d{10}$")


class PatientLinkRequestOut(BaseModel):
    """Status and metadata of a hospital-to-patient link confirmation request."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    hospital_name: str
    patient_uid: str
    status: LinkRequestStatus
    patient_id: UUID | None = None
    patient_name: str | None = None
    consent_id: UUID | None = None
    created_at: datetime
    expires_at: datetime
    responded_at: datetime | None = None


class RespondLinkRequestPayload(BaseModel):
    """Patient decision on a hospital link confirmation popup."""

    action: Literal["confirm", "reject"]


class HospitalAddReportPayload(BaseModel):
    """Hospital clinical report creation payload for a linked patient."""

    fhir_resource_type: str = Field(default="DiagnosticReport", min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=255)
    summary: str = Field(min_length=2, max_length=4000)
    report_date: datetime | None = None


class HospitalConsentOut(BaseModel):
    """Hospital-scoped view of DPDP consents granted to the authenticated hospital."""

    id: UUID
    patient_id: UUID
    patient_uid: str | None = None
    patient_name: str | None = None
    hospital_id: UUID
    hospital_name: str
    request_id: UUID | None = None
    purpose: str
    scope: str
    status: ConsentStatus
    granted_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
