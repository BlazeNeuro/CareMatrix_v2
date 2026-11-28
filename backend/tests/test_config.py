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


def test_foreign_region_database_url_allowed_with_override_or_render(monkeypatch) -> None:
    """Allow non-India DATABASE_URL when explicitly opted in or running on Render."""
    foreign_url = (
        "postgresql://user:pass@ep-bold-cake.us-east-1.aws.neon.tech/neondb?sslmode=require"
    )
    with_flag = Settings(
        APP_ENV="staging",
        ALLOW_FOREIGN_DATABASE_RESIDENCY=True,
        DATABASE_URL=foreign_url,
    )
    assert "us-east-1.aws.neon.tech" in with_flag.DATABASE_URL

    monkeypatch.setenv("RENDER", "true")
    on_render = Settings(
        APP_ENV="staging",
        DATABASE_URL=foreign_url,
    )
    assert "us-east-1.aws.neon.tech" in on_render.DATABASE_URL


def test_production_cannot_disable_explicit_dpdp_consent() -> None:
    """Production mode must enforce explicit patient consent."""
    with pytest.raises(ValidationError, match="cannot be disabled in production"):
        Settings(APP_ENV="production", DPDP_REQUIRE_EXPLICIT_CONSENT=False)


def test_neon_paid_singapore_object_storage_and_postgres_accepted() -> None:
    """Paid Neon Launch/Scale in ap-southeast-1 pairs cleanly with India ap-south-1 KMS."""
    settings = Settings(
        APP_ENV="production",
        DATA_RESIDENCY_REGION="ap-south-1",
        AWS_REGION="ap-south-1",
        STORAGE_PROVIDER="neon",
        NEON_PLAN="scale",
        ALLOW_NEON_SINGAPORE_RESIDENCY=True,
        AWS_ENDPOINT_URL_S3="https://br-prod-main.storage.c-1.ap-southeast-1.aws.neon.tech",
        NEON_OBJECT_STORAGE_BUCKET="medilink-reports-neon-ap-southeast-1",
        NEON_OBJECT_STORAGE_REGION="ap-southeast-1",
        DATABASE_URL="postgresql+asyncpg://user:pass@ep-cool-darkness.ap-southeast-1.aws.neon.tech/medilink",
        KEYCLOAK_SERVER_URL="https://auth.medilink.in",
        OAUTH_ISSUER_BASE_URL="https://api.medilink.in",
        ABDM_BASE_URL="https://live.abdm.gov.in",
        CORS_ORIGINS=["https://dashboard.medilink.in"],
    )
    assert settings.effective_s3_region == "ap-southeast-1"
    assert settings.effective_s3_bucket == "medilink-reports-neon-ap-southeast-1"
    assert (
        settings.effective_s3_endpoint_url
        == "https://br-prod-main.storage.c-1.ap-southeast-1.aws.neon.tech"
    )
    assert settings.effective_s3_addressing_style == "path"


def test_neon_us_or_non_tls_storage_region_is_rejected() -> None:
    """Reject Neon Object Storage outside ap-southeast-1 and enforce HTTPS in prod."""
    with pytest.raises(ValidationError, match="NEON_OBJECT_STORAGE_REGION"):
        Settings(
            STORAGE_PROVIDER="neon",
            NEON_OBJECT_STORAGE_REGION="us-east-2",
        )
    with pytest.raises(ValidationError, match="https://"):
        Settings(
            APP_ENV="production",
            STORAGE_PROVIDER="neon",
            AWS_ENDPOINT_URL_S3="http://insecure.storage.c-1.ap-southeast-1.aws.neon.tech",
            KEYCLOAK_SERVER_URL="https://auth.medilink.in",
            OAUTH_ISSUER_BASE_URL="https://api.medilink.in",
            ABDM_BASE_URL="https://live.abdm.gov.in",
            CORS_ORIGINS=["https://dashboard.medilink.in"],
        )


def test_cloud_deploy_normalizes_neon_url_redis_and_cors(monkeypatch) -> None:
    """Neon postgresql://?sslmode=require and comma-separated CORS_ORIGINS parse cleanly."""
    monkeypatch.setenv("CORS_ORIGINS", "https://carematrix-v2.vercel.app, http://localhost:3000")
    settings = Settings(
        APP_ENV="staging",
        ALLOW_NEON_SINGAPORE_RESIDENCY=True,
        DATABASE_URL="postgresql://neondb_owner:secret@ep-demo.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
        REDIS_URL="redis://red-abc123:6379",
    )
    assert settings.DATABASE_URL == (
        "postgresql+asyncpg://neondb_owner:secret@ep-demo.ap-southeast-1.aws.neon.tech/neondb?ssl=require"
    )
    assert settings.CELERY_BROKER_URL == "redis://red-abc123:6379"
    assert settings.CELERY_RESULT_BACKEND == "redis://red-abc123:6379"
    assert settings.CORS_ORIGINS == ["https://carematrix-v2.vercel.app", "http://localhost:3000"]
