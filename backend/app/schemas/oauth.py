"""Pydantic schemas for OAuth2 Client Credentials and developer app onboarding."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.scopes import validate_requested_scopes


class RegisterClientPayload(BaseModel):
    """Hospital admin payload to register an external HIS/EMR OAuth2 client."""

    app_name: str = Field(min_length=2, max_length=255)
    allowed_scopes: list[str] = Field(min_length=1)

    @field_validator("allowed_scopes")
    @classmethod
    def check_smart_scopes(cls, value: list[str]) -> list[str]:
        """Ensure every allowed scope belongs to the SMART on FHIR catalog."""
        return validate_requested_scopes(value)


class ClientSummaryOut(BaseModel):
    """External OAuth client metadata without secret material."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    app_name: str
    client_id: str
    secret_prefix: str
    allowed_scopes: list[str]
    is_active: bool
    secret_version: int
    created_at: datetime
    rotated_at: datetime | None = None
    revoked_at: datetime | None = None


class ClientSecretOut(ClientSummaryOut):
    """One-time response including plaintext client_secret on register or rotate."""

    client_secret: str


class OAuthTokenResponse(BaseModel):
    """RFC 6749 OAuth 2.0 access token response."""

    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    scope: str
