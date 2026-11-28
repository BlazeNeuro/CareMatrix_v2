"""Pydantic schemas for inter-hospital requests, responses, and audit events."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.request import RequestStatus, RequestUrgency, ResourceType
from app.models.request_response import ResponseStatus


class CreateRequestPayload(BaseModel):
    """Payload to raise an emergency resource request without patient identity."""

    model_config = ConfigDict(extra="forbid")

    hospital_id: UUID
    resource_type: ResourceType
    resource_name: str = Field(min_length=1, max_length=255)
    quantity: int = Field(gt=0, le=100000)
    urgency: RequestUrgency = RequestUrgency.MEDIUM
    expires_in_minutes: int | None = Field(default=None, ge=1, le=1440)


class RequestOut(BaseModel):
    """Public request representation (contains zero patient identity)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    resource_type: ResourceType
    resource_name: str
    quantity: int
    urgency: RequestUrgency
    status: RequestStatus
    current_radius_km: float
    created_at: datetime
    expires_at: datetime


class RequestCreatedOut(RequestOut):
    """Response returned when raising a new request, including initial alert count."""

    notified_hospital_count: int


class RequestSummaryOut(RequestOut):
    """List-view request projection enriched with requesting hospital name and distance."""

    hospital_name: str
    distance_km: float | None = None
    response_count: int = 0
    my_response_status: ResponseStatus | None = None
    my_eta_minutes: int | None = None
    my_response_note: str | None = None


class RespondRequestPayload(BaseModel):
    """Hospital accept/decline payload for an open request."""

    model_config = ConfigDict(extra="forbid")

    responding_hospital_id: UUID
    status: ResponseStatus
    eta_minutes: int | None = Field(default=None, ge=0, le=1440)
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_eta_for_accept(self) -> "RespondRequestPayload":
        """Require ETA when a hospital accepts a request."""
        if self.status == ResponseStatus.ACCEPTED and self.eta_minutes is None:
            raise ValueError("eta_minutes is required when accepting a request.")
        return self


class RequestResponseOut(BaseModel):
    """Persisted response from a nearby hospital."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    request_id: UUID
    responding_hospital_id: UUID
    status: ResponseStatus
    eta_minutes: int | None
    note: str | None
    responded_at: datetime


class CloseRequestPayload(BaseModel):
    """Payload for the requesting hospital to close its request."""

    model_config = ConfigDict(extra="forbid")

    hospital_id: UUID


class AuditEventOut(BaseModel):
    """Audit event projection for request lifecycle inspection."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    entity_type: str
    entity_id: UUID
    event_type: str
    payload_json: dict[str, Any]
    chain_tx_hash: str | None
    created_at: datetime


class NotifiedHospitalOut(BaseModel):
    """Notified hospital coordinates and ring distance for map visualization."""

    hospital_id: UUID
    name: str
    latitude: float
    longitude: float
    radius_km: float
    distance_km: float
    notified_at: datetime


class RequestDetailOut(RequestOut):
    """Request paired with coordinates, notified hospitals, responses, and audit trail."""

    hospital_name: str
    hospital_latitude: float
    hospital_longitude: float
    notified_hospitals: list[NotifiedHospitalOut]
    responses: list[RequestResponseOut]
    audit_events: list[AuditEventOut]
