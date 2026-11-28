"""Hospital request/response schemas including registration and PostGIS spatial queries."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HospitalOut(BaseModel):
    """Public hospital representation without sensitive user credentials."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    registration_no: str
    address: str
    verified: bool
    contact: str
    latitude: float
    longitude: float
    created_at: datetime


class HospitalNearbyOut(HospitalOut):
    """Hospital paired with geodesic distance in kilometers from query point."""

    distance_km: float


def _validate_email_format(value: str) -> str:
    """Normalize and validate basic email structure without extra dependencies."""
    normalized = value.strip().lower()
    local, sep, domain = normalized.partition("@")
    if not sep or not local or "." not in domain:
        raise ValueError("Must be a valid email address.")
    return normalized


class HospitalRegisterPayload(BaseModel):
    """Payload to register a hospital node and its initial admin account."""

    name: str = Field(min_length=2, max_length=255)
    registration_no: str = Field(min_length=2, max_length=128)
    address: str = Field(min_length=4, max_length=500)
    contact: str = Field(min_length=5, max_length=64)
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    admin_email: str = Field(min_length=5, max_length=255)

    @field_validator("admin_email")
    @classmethod
    def validate_admin_email(cls, value: str) -> str:
        return _validate_email_format(value)


class HospitalDevLoginPayload(BaseModel):
    """Local development hospital staff sign-in payload."""

    hospital_id: UUID
    email: str = Field(min_length=5, max_length=255)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_email_format(value)


class HospitalAuthResponse(BaseModel):
    """Authenticated hospital session returned after registration or dev login."""

    hospital: HospitalOut
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    email: str
