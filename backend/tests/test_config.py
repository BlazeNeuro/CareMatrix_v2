"""Tests for DPDP Act 2023 config validation and India data residency."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_default_settings_enforce_mumbai_india_residency() -> None:
    """Default configuration pins both residency and AWS S3/KMS to ap-south-1."""
    settings = Settings()
    assert settings.DATA_RESIDENCY_REGION == "ap-south-1"
    assert settings.AWS_REGION == "ap-south-1"
    assert settings.DPDP_REQUIRE_EXPLICIT_CONSENT is True
    assert settings.keycloak_issuer == "http://localhost:8080/realms/hospitals"
    assert (
        settings.keycloak_jwks_url
        == "http://localhost:8080/realms/hospitals/protocol/openid-connect/certs"
    )
    assert settings.patients_issuer == "http://localhost:8080/realms/patients"


def test_hyderabad_india_region_is_accepted_when_matched() -> None:
    """Secondary AWS India region ap-south-2 is allowed when consistent."""
    settings = Settings(DATA_RESIDENCY_REGION="ap-south-2", AWS_REGION="ap-south-2")
    assert settings.AWS_REGION == "ap-south-2"


@pytest.mark.parametrize("bad_region", ["us-east-1", "eu-west-1", "ap-southeast-1"])
def test_non_india_aws_region_is_rejected(bad_region: str) -> None:
    """Reject non-India AWS regions to enforce DPDP data localization."""
    with pytest.raises(ValidationError, match="Indian region"):
        Settings(DATA_RESIDENCY_REGION=bad_region, AWS_REGION=bad_region)


def test_mismatched_data_residency_and_aws_region_is_rejected() -> None:
    """Reject configuration where AWS_REGION differs from DATA_RESIDENCY_REGION."""
    with pytest.raises(ValidationError, match="must match DATA_RESIDENCY_REGION"):
        Settings(DATA_RESIDENCY_REGION="ap-south-1", AWS_REGION="ap-south-2")


def test_foreign_region_database_url_is_rejected() -> None:
    """Reject database URLs pointing to non-India cloud regions like us-east-1."""
    foreign_url = (
        "postgresql+psycopg://user:pass@ep-bold-cake.us-east-1.aws.neon.tech/neondb"
    )
    with pytest.raises(ValidationError, match="non-India cloud region"):
        Settings(DATABASE_URL=foreign_url)


def test_production_cannot_disable_explicit_dpdp_consent() -> None:
    """Production mode must enforce explicit patient consent."""
    with pytest.raises(ValidationError, match="cannot be disabled in production"):
        Settings(APP_ENV="production", DPDP_REQUIRE_EXPLICIT_CONSENT=False)
