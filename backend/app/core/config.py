"""Application settings with DPDP Act 2023 India data residency & OAuth2 rules."""

import json
import os
import re
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ALLOWED_INDIA_REGIONS: frozenset[str] = frozenset({"ap-south-1", "ap-south-2"})
ALLOWED_NEON_OBJECT_REGIONS: frozenset[str] = frozenset({"ap-southeast-1"})
ALLOWED_ENCRYPTED_STORAGE_REGIONS: frozenset[str] = (
    ALLOWED_INDIA_REGIONS | ALLOWED_NEON_OBJECT_REGIONS
)
_FOREIGN_CLOUD_REGION_PATTERN = re.compile(
    r"(?:^|[.-])(us|eu|ca|sa|me|af|il)-(?:north|south|east|west|central)-\d(?:[.-]|$)"
    r"|(?:^|[.-])ap-(?:northeast|southeast|east)-\d(?:[.-]|$)",
    re.IGNORECASE,
)
_NEON_SINGAPORE_DB_PATTERN = re.compile(
    r"\.ap-southeast-1\.aws\.neon\.tech",
    re.IGNORECASE,
)


class Settings(BaseSettings):
    """Typed environment settings validated at startup."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "MediLink API"
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_JSON: bool = True

    # DPDP Act 2023: India data residency & explicit consent
    DATA_RESIDENCY_REGION: str = "ap-south-1"
    AWS_REGION: str = "ap-south-1"
    AWS_S3_BUCKET: str = "medilink-reports-ap-south-1"
    AWS_KMS_KEY_ID: str = "alias/medilink-reports-dev"
    AWS_ENDPOINT_URL: str | None = None
    AWS_ACCESS_KEY_ID: str | None = None
    AWS_SECRET_ACCESS_KEY: str | None = None

    # Neon Paid Platform (Launch/Scale) + Neon Object Storage (ap-southeast-1 ciphertext)
    # Plaintext NEVER leaves India: DEKs are wrapped in AWS KMS (ap-south-1).
    STORAGE_PROVIDER: Literal["s3", "neon", "localstack"] = "s3"
    NEON_PLAN: Literal["launch", "scale"] = "scale"
    ALLOW_NEON_SINGAPORE_RESIDENCY: bool = False
    ALLOW_FOREIGN_DATABASE_RESIDENCY: bool = False
    AWS_ENDPOINT_URL_S3: str | None = None
    NEON_OBJECT_STORAGE_BUCKET: str | None = None
    NEON_OBJECT_STORAGE_REGION: str = "ap-southeast-1"
    NEON_ACCESS_KEY_ID: str | None = None
    NEON_SECRET_ACCESS_KEY: str | None = None
    DPDP_REQUIRE_EXPLICIT_CONSENT: bool = True

    # PostgreSQL + PostGIS (SQLAlchemy 2.0 Async)
    DATABASE_URL: str = (
        "postgresql+asyncpg://medilink:medilink_dev_secret@localhost:5433/medilink"
    )
    DB_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=20, ge=0, le=100)

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    CELERY_TASK_ALWAYS_EAGER: bool = False

    # Notification providers (plug real keys via env in production)
    FCM_SERVER_KEY: str | None = None
    MSG91_AUTH_KEY: str | None = None
    MSG91_SENDER_ID: str = "MEDLNK"

    # Keycloak OAuth2 / OIDC (Realms: hospitals and patients)
    KEYCLOAK_SERVER_URL: str = "http://localhost:8080"
    KEYCLOAK_REALM: str = "hospitals"
    KEYCLOAK_HOSPITALS_REALM: str = "hospitals"
    KEYCLOAK_PATIENTS_REALM: str = "patients"
    KEYCLOAK_AUDIENCE: str = "medilink-backend"
    KEYCLOAK_JWKS_CACHE_TTL_SECONDS: int = Field(default=300, ge=10, le=86400)

    # External Client Credentials OAuth2 token issuance & rate limiting
    OAUTH_ISSUER_BASE_URL: str = "http://localhost:8000"
    OAUTH_RSA_PRIVATE_KEY_PEM: str | None = None
    ACCESS_TOKEN_TTL_SECONDS: int = Field(default=900, ge=60, le=3600)
    MAX_TOKEN_TTL_SECONDS: int = Field(default=900, ge=60, le=3600)
    RATE_LIMIT_TOKEN_PER_MINUTE: int = Field(default=20, ge=1, le=1000)
    RATE_LIMIT_API_PER_MINUTE: int = Field(default=120, ge=1, le=10000)

    # Hyperledger Besu Audit Layer
    BESU_ENABLED: bool = False
    BESU_RPC_URL: str = "http://localhost:8545"
    BESU_CHAIN_ID: int = 1337
    BESU_SIGNER_PRIVATE_KEY: str | None = None
    BESU_HOSPITAL_REGISTRY_ADDRESS: str | None = None
    BESU_REQUEST_LEDGER_ADDRESS: str | None = None
    BESU_CONSENT_REGISTRY_ADDRESS: str | None = None
    BESU_REPORT_REGISTRY_ADDRESS: str | None = None
    BESU_DEPLOYMENTS_FILE: str | None = None
    CHAIN_RETRY_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=20)
    CHAIN_RETRY_BASE_SECONDS: int = Field(default=15, ge=1, le=600)

    # ABDM Sandbox / Gateway Integration
    ABDM_MODE: Literal["sandbox", "production"] = "sandbox"
    ABDM_BASE_URL: str = "https://dev.abdm.gov.in/gateway"
    ABDM_CM_ID: str = "sbx"
    ABDM_CLIENT_ID: str | None = None
    ABDM_CLIENT_SECRET: str | None = None

    # AWS Secrets Manager & TLS / CORS Hardening
    AWS_SECRETS_MANAGER_SECRET_ID: str | None = None
    REQUIRE_TLS_ENDPOINTS: bool = False

    # CORS
    CORS_ORIGINS: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    CORS_ORIGIN_REGEX: str | None = None

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, value: object) -> object:
        """Convert plain postgres:// or Neon postgresql:// URLs to asyncpg format."""
        if not isinstance(value, str):
            return value
        raw = value.strip()
        if raw.startswith("postgres://"):
            raw = "postgresql+asyncpg://" + raw[len("postgres://") :]
        elif raw.startswith("postgresql://"):
            raw = "postgresql+asyncpg://" + raw[len("postgresql://") :]

        if raw.startswith("postgresql+asyncpg://") and "?" in raw:
            parts = urlsplit(raw)
            query_items = []
            for key, val in parse_qsl(parts.query, keep_blank_values=True):
                if key == "sslmode":
                    query_items.append(("ssl", val))
                elif key == "channel_binding":
                    continue
                else:
                    query_items.append((key, val))
            raw = urlunsplit(
                (parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment)
            )
        return raw

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        """Accept comma-separated origins or JSON arrays."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                return json.loads(stripped)
            return [item.strip().rstrip("/") for item in stripped.split(",") if item.strip()]
        return value

    @property
    def keycloak_issuer(self) -> str:
        """Return canonical OIDC issuer URL for the primary Keycloak realm."""
        base = self.KEYCLOAK_SERVER_URL.rstrip("/")
        return f"{base}/realms/{self.KEYCLOAK_HOSPITALS_REALM}"

    @property
    def keycloak_jwks_url(self) -> str:
        """Return JWKS endpoint URL for the primary Keycloak realm."""
        return f"{self.keycloak_issuer}/protocol/openid-connect/certs"

    @property
    def hospitals_issuer(self) -> str:
        """Return canonical issuer URL for the Keycloak hospitals realm."""
        base = self.KEYCLOAK_SERVER_URL.rstrip("/")
        return f"{base}/realms/{self.KEYCLOAK_HOSPITALS_REALM}"

    @property
    def patients_issuer(self) -> str:
        """Return canonical issuer URL for the Keycloak patients realm."""
        base = self.KEYCLOAK_SERVER_URL.rstrip("/")
        return f"{base}/realms/{self.KEYCLOAK_PATIENTS_REALM}"

    @property
    def oauth_issuer(self) -> str:
        """Return issuer URL for locally minted Client Credentials JWTs."""
        return f"{self.OAUTH_ISSUER_BASE_URL.rstrip('/')}/oauth"

    @property
    def effective_s3_endpoint_url(self) -> str | None:
        """Resolve S3 endpoint URL (Neon AWS_ENDPOINT_URL_S3 takes precedence for neon)."""
        if self.STORAGE_PROVIDER == "neon":
            return self.AWS_ENDPOINT_URL_S3 or self.AWS_ENDPOINT_URL
        return self.AWS_ENDPOINT_URL

    @property
    def effective_s3_region(self) -> str:
        """Resolve bucket region (ap-southeast-1 for Neon Object Storage, else AWS_REGION)."""
        if self.STORAGE_PROVIDER == "neon":
            return self.NEON_OBJECT_STORAGE_REGION
        return self.AWS_REGION

    @property
    def effective_s3_bucket(self) -> str:
        """Resolve encrypted report bucket name for the active storage provider."""
        if self.STORAGE_PROVIDER == "neon" and self.NEON_OBJECT_STORAGE_BUCKET:
            return self.NEON_OBJECT_STORAGE_BUCKET
        return self.AWS_S3_BUCKET

    @property
    def effective_s3_access_key_id(self) -> str | None:
        """Resolve S3 access key (Neon `nak_...` key or AWS access key)."""
        if self.STORAGE_PROVIDER == "neon":
            return self.NEON_ACCESS_KEY_ID or self.AWS_ACCESS_KEY_ID
        return self.AWS_ACCESS_KEY_ID

    @property
    def effective_s3_secret_access_key(self) -> str | None:
        """Resolve S3 secret key (Neon `nsk_...` key or AWS secret key)."""
        if self.STORAGE_PROVIDER == "neon":
            return self.NEON_SECRET_ACCESS_KEY or self.AWS_SECRET_ACCESS_KEY
        return self.AWS_SECRET_ACCESS_KEY

    @property
    def effective_s3_addressing_style(self) -> str:
        """Use path-style S3 addressing (required by Neon Object Storage and LocalStack)."""
        return "path"

    @property
    def realm_jwks_map(self) -> dict[str, str]:
        """Map trusted JWT issuers to their JWKS endpoints."""
        return {
            self.hospitals_issuer: f"{self.hospitals_issuer}/protocol/openid-connect/certs",
            self.patients_issuer: f"{self.patients_issuer}/protocol/openid-connect/certs",
        }

    @model_validator(mode="after")
    def validate_dpdp_compliance(self) -> "Settings":
        """Enforce India data residency, mandatory consent, and token TTL bounds."""
        if self.DATA_RESIDENCY_REGION not in ALLOWED_INDIA_REGIONS:
            raise ValueError(
                f"DATA_RESIDENCY_REGION must be an Indian region "
                f"({sorted(ALLOWED_INDIA_REGIONS)}), got '{self.DATA_RESIDENCY_REGION}'."
            )

        if self.AWS_REGION not in ALLOWED_INDIA_REGIONS:
            raise ValueError(
                f"AWS_REGION must be an Indian region ({sorted(ALLOWED_INDIA_REGIONS)}) "
                f"to comply with India's DPDP Act 2023, got '{self.AWS_REGION}'."
            )

        if self.AWS_REGION != self.DATA_RESIDENCY_REGION:
            raise ValueError(
                f"AWS_REGION ('{self.AWS_REGION}') must match DATA_RESIDENCY_REGION "
                f"('{self.DATA_RESIDENCY_REGION}')."
            )

        if _FOREIGN_CLOUD_REGION_PATTERN.search(self.DATABASE_URL):
            is_render_runtime = (
                os.getenv("RENDER", "").strip().lower() == "true"
                or bool(os.getenv("RENDER_EXTERNAL_HOSTNAME"))
            )
            is_approved_non_india_db = (
                self.ALLOW_FOREIGN_DATABASE_RESIDENCY
                or is_render_runtime
                or (
                    self.ALLOW_NEON_SINGAPORE_RESIDENCY
                    and bool(_NEON_SINGAPORE_DB_PATTERN.search(self.DATABASE_URL))
                )
            )
            if not is_approved_non_india_db:
                raise ValueError(
                    "DATABASE_URL appears to reference a non-India cloud region, "
                    "which violates DPDP Act 2023 data residency requirements."
                )

        if self.STORAGE_PROVIDER == "neon":
            if self.NEON_OBJECT_STORAGE_REGION not in ALLOWED_NEON_OBJECT_REGIONS:
                raise ValueError(
                    f"NEON_OBJECT_STORAGE_REGION must be {sorted(ALLOWED_NEON_OBJECT_REGIONS)} "
                    f"(closest Neon region to India), got '{self.NEON_OBJECT_STORAGE_REGION}'."
                )
            endpoint = self.effective_s3_endpoint_url
            if self.APP_ENV == "production" and not endpoint:
                raise ValueError(
                    "AWS_ENDPOINT_URL_S3 must be set when STORAGE_PROVIDER='neon' in production."
                )
            if endpoint and (self.APP_ENV == "production" or self.REQUIRE_TLS_ENDPOINTS):
                if not endpoint.startswith("https://"):
                    raise ValueError(
                        "Neon Object Storage AWS_ENDPOINT_URL_S3 must use https:// under TLS mode."
                    )

        if self.ACCESS_TOKEN_TTL_SECONDS > self.MAX_TOKEN_TTL_SECONDS:
            raise ValueError(
                "ACCESS_TOKEN_TTL_SECONDS cannot exceed MAX_TOKEN_TTL_SECONDS."
            )

        if self.APP_ENV == "production" and not self.DPDP_REQUIRE_EXPLICIT_CONSENT:
            raise ValueError(
                "DPDP_REQUIRE_EXPLICIT_CONSENT cannot be disabled in production."
            )

        if self.APP_ENV in ("staging", "production"):
            if any("*" in origin for origin in self.CORS_ORIGINS):
                raise ValueError(
                    "Wildcard CORS origins are forbidden in staging/production."
                )

        if (
            self.REDIS_URL != "redis://localhost:6379/0"
            and self.CELERY_BROKER_URL == "redis://localhost:6379/1"
        ):
            self.CELERY_BROKER_URL = self.REDIS_URL
        if (
            self.REDIS_URL != "redis://localhost:6379/0"
            and self.CELERY_RESULT_BACKEND == "redis://localhost:6379/2"
        ):
            self.CELERY_RESULT_BACKEND = self.REDIS_URL

        render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME")
        if render_host and self.OAUTH_ISSUER_BASE_URL == "http://localhost:8000":
            self.OAUTH_ISSUER_BASE_URL = f"https://{render_host}"

        if self.APP_ENV == "production" or self.REQUIRE_TLS_ENDPOINTS:
            for attr_name in (
                "KEYCLOAK_SERVER_URL",
                "OAUTH_ISSUER_BASE_URL",
                "ABDM_BASE_URL",
            ):
                val = getattr(self, attr_name)
                if not str(val).startswith("https://"):
                    raise ValueError(
                        f"{attr_name} must use https:// when TLS enforcement is active."
                    )

        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
