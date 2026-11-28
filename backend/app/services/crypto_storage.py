"""Client-side-style AES-256-GCM envelope encryption + AWS KMS/S3 (ap-south-1) storage."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from threading import Lock
from typing import Annotated, Any, Protocol
from uuid import UUID

import boto3
from botocore.config import Config as BotoConfig
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends

from app.core.config import (
    ALLOWED_ENCRYPTED_STORAGE_REGIONS,
    ALLOWED_INDIA_REGIONS,
    Settings,
    get_settings,
)

ENCRYPTION_ALGORITHM = "AES-256-GCM"


class TamperDetectedError(Exception):
    """Raised when SHA-256 verification or AES-GCM authentication tag check fails."""


class StorageObjectNotFoundError(Exception):
    """Raised when an encrypted report object is missing from S3."""


@dataclass(slots=True)
class EncryptedUploadResult:
    """Result of encrypting a report with a per-report DEK and uploading to S3."""

    s3_bucket: str
    s3_object_key: str
    s3_region: str
    sha256_hash: str
    encrypted_dek_b64: str
    kms_key_id: str
    nonce_b64: str
    encryption_alg: str
    encrypted_size_bytes: int


@dataclass(slots=True)
class IntegrityCheckResult:
    """Comparison result between recomputed S3 ciphertext SHA-256 and stored/on-chain hash."""

    integrity_verified: bool
    stored_sha256: str
    recomputed_sha256: str
    on_chain_sha256: str | None
    chain_tx_hash: str | None
    gcm_tag_valid: bool
    detail: str


class KmsS3Backend(Protocol):
    """Minimal KMS + S3 protocol allowing LocalStack boto3 or in-memory backends."""

    def generate_data_key(
        self,
        *,
        key_id: str,
        encryption_context: dict[str, str],
    ) -> tuple[bytes, bytes, str]:
        """Return `(plaintext_dek_32b, kms_wrapped_dek_bytes, resolved_key_id)`."""

    def decrypt_data_key(
        self,
        *,
        wrapped_dek: bytes,
        encryption_context: dict[str, str],
    ) -> bytes:
        """Unwrap `wrapped_dek` via KMS and return 32-byte plaintext DEK."""

    def put_object(
        self,
        *,
        bucket: str,
        key: str,
        body: bytes,
        metadata: dict[str, str],
    ) -> None:
        """Store encrypted object bytes in S3 (`ap-south-1`)."""

    def get_object(self, *, bucket: str, key: str) -> bytes:
        """Fetch raw encrypted object bytes from S3."""

    def delete_object(self, *, bucket: str, key: str) -> None:
        """Delete an encrypted object from S3 (used for DPDP right to erasure)."""


class Boto3KmsS3Backend:
    """Production AWS KMS (India ap-south-1) + S3 / Neon Object Storage / LocalStack backend."""

    def __init__(self, settings: Settings) -> None:
        if settings.AWS_REGION not in ALLOWED_INDIA_REGIONS:
            raise ValueError(
                f"KMS key wrapping requires India residency ({sorted(ALLOWED_INDIA_REGIONS)})."
            )
        allowed_s3 = (
            ALLOWED_ENCRYPTED_STORAGE_REGIONS
            if settings.STORAGE_PROVIDER == "neon"
            else ALLOWED_INDIA_REGIONS
        )
        s3_region = settings.effective_s3_region
        if s3_region not in allowed_s3:
            raise ValueError(
                f"S3 storage region '{s3_region}' is outside approved regions "
                f"({sorted(allowed_s3)})."
            )

        self._region = settings.AWS_REGION
        self._s3_region = s3_region

        kms_kwargs: dict[str, Any] = {
            "region_name": settings.AWS_REGION,
            "config": BotoConfig(retries={"max_attempts": 3, "mode": "standard"}),
        }
        if settings.AWS_ENDPOINT_URL:
            kms_kwargs["endpoint_url"] = settings.AWS_ENDPOINT_URL
        if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
            kms_kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
            kms_kwargs["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY

        s3_kwargs: dict[str, Any] = {
            "region_name": s3_region,
            "config": BotoConfig(
                retries={"max_attempts": 3, "mode": "standard"},
                s3={"addressing_style": settings.effective_s3_addressing_style},
            ),
        }
        if settings.effective_s3_endpoint_url:
            s3_kwargs["endpoint_url"] = settings.effective_s3_endpoint_url
        if settings.effective_s3_access_key_id and settings.effective_s3_secret_access_key:
            s3_kwargs["aws_access_key_id"] = settings.effective_s3_access_key_id
            s3_kwargs["aws_secret_access_key"] = settings.effective_s3_secret_access_key

        self._kms = boto3.client("kms", **kms_kwargs)
        self._s3 = boto3.client("s3", **s3_kwargs)

    def generate_data_key(
        self,
        *,
        key_id: str,
        encryption_context: dict[str, str],
    ) -> tuple[bytes, bytes, str]:
        resp = self._kms.generate_data_key(
            KeyId=key_id,
            KeySpec="AES_256",
            EncryptionContext=encryption_context,
        )
        return (
            bytes(resp["Plaintext"]),
            bytes(resp["CiphertextBlob"]),
            str(resp.get("KeyId") or key_id),
        )

    def decrypt_data_key(
        self,
        *,
        wrapped_dek: bytes,
        encryption_context: dict[str, str],
    ) -> bytes:
        resp = self._kms.decrypt(
            CiphertextBlob=wrapped_dek,
            EncryptionContext=encryption_context,
        )
        return bytes(resp["Plaintext"])

    def put_object(
        self,
        *,
        bucket: str,
        key: str,
        body: bytes,
        metadata: dict[str, str],
    ) -> None:
        self._s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=body,
            ContentType="application/octet-stream",
            Metadata=metadata,
        )

    def get_object(self, *, bucket: str, key: str) -> bytes:
        try:
            resp = self._s3.get_object(Bucket=bucket, Key=key)
            return bytes(resp["Body"].read())
        except Exception as exc:
            error_code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if error_code in ("NoSuchKey", "404", "NoSuchBucket"):
                raise StorageObjectNotFoundError(
                    f"S3 object 's3://{bucket}/{key}' was not found."
                ) from exc
            raise

    def delete_object(self, *, bucket: str, key: str) -> None:
        self._s3.delete_object(Bucket=bucket, Key=key)


class InMemoryKmsS3Backend:
    """In-process KMS envelope wrapping + S3 object store for isolated tests."""

    def __init__(self, master_kek: bytes | None = None) -> None:
        self._master_kek = master_kek or hashlib.sha256(
            b"medilink-local-ap-south-1-kms-master-key"
        ).digest()
        self.objects: dict[tuple[str, str], bytes] = {}
        self.metadata: dict[tuple[str, str], dict[str, str]] = {}
        self._lock = Lock()

    def _ctx_aad(self, encryption_context: dict[str, str]) -> bytes:
        return json.dumps(encryption_context, sort_keys=True).encode("utf-8")

    def generate_data_key(
        self,
        *,
        key_id: str,
        encryption_context: dict[str, str],
    ) -> tuple[bytes, bytes, str]:
        plaintext_dek = os.urandom(32)
        nonce = os.urandom(12)
        wrapped_payload = AESGCM(self._master_kek).encrypt(
            nonce,
            plaintext_dek,
            self._ctx_aad(encryption_context),
        )
        return plaintext_dek, nonce + wrapped_payload, key_id

    def decrypt_data_key(
        self,
        *,
        wrapped_dek: bytes,
        encryption_context: dict[str, str],
    ) -> bytes:
        if len(wrapped_dek) <= 12:
            raise TamperDetectedError("Corrupted KMS wrapped data key.")
        nonce, ciphertext = wrapped_dek[:12], wrapped_dek[12:]
        try:
            return AESGCM(self._master_kek).decrypt(
                nonce,
                ciphertext,
                self._ctx_aad(encryption_context),
            )
        except InvalidTag as exc:
            raise TamperDetectedError(
                "KMS data key unwrap failed authentication check."
            ) from exc

    def put_object(
        self,
        *,
        bucket: str,
        key: str,
        body: bytes,
        metadata: dict[str, str],
    ) -> None:
        with self._lock:
            self.objects[(bucket, key)] = bytes(body)
            self.metadata[(bucket, key)] = dict(metadata)

    def get_object(self, *, bucket: str, key: str) -> bytes:
        with self._lock:
            obj = self.objects.get((bucket, key))
        if obj is None:
            raise StorageObjectNotFoundError(
                f"S3 object 's3://{bucket}/{key}' was not found."
            )
        return obj

    def delete_object(self, *, bucket: str, key: str) -> None:
        with self._lock:
            self.objects.pop((bucket, key), None)
            self.metadata.pop((bucket, key), None)


class EncryptedReportStorageService:
    """Client-side AES-256-GCM encryption + KMS key wrapping + S3 (ap-south-1)."""

    def __init__(self, backend: KmsS3Backend, settings: Settings) -> None:
        if settings.AWS_REGION not in ALLOWED_INDIA_REGIONS:
            raise ValueError(
                f"Data residency violation: AWS_REGION must be in {sorted(ALLOWED_INDIA_REGIONS)}."
            )
        self._backend = backend
        self._settings = settings

    @property
    def backend(self) -> KmsS3Backend:
        """Expose storage backend (useful for test tamper simulation)."""
        return self._backend

    @staticmethod
    def _aad(*, patient_id: UUID, report_id: UUID, content_type: str) -> bytes:
        return f"medilink:{patient_id}:{report_id}:{content_type}".encode()

    @staticmethod
    def _kms_context(*, patient_id: UUID, report_id: UUID, region: str) -> dict[str, str]:
        return {
            "app": "medilink",
            "patient_id": str(patient_id),
            "report_id": str(report_id),
            "residency": region,
        }

    def encrypt_and_upload(
        self,
        *,
        report_id: UUID,
        patient_id: UUID,
        plaintext_bytes: bytes,
        content_type: str,
        filename: str,
    ) -> EncryptedUploadResult:
        """Encrypt bytes locally with a unique DEK, wrap via KMS, hash, and put to S3/Neon."""
        s3_region = self._settings.effective_s3_region
        kms_region = (
            s3_region if s3_region in ALLOWED_INDIA_REGIONS else self._settings.AWS_REGION
        )
        bucket = self._settings.effective_s3_bucket
        kms_context = self._kms_context(
            patient_id=patient_id,
            report_id=report_id,
            region=kms_region,
        )
        dek, wrapped_dek, resolved_key_id = self._backend.generate_data_key(
            key_id=self._settings.AWS_KMS_KEY_ID,
            encryption_context=kms_context,
        )

        nonce = os.urandom(12)
        aad = self._aad(
            patient_id=patient_id,
            report_id=report_id,
            content_type=content_type,
        )
        ciphertext = AESGCM(dek).encrypt(nonce, plaintext_bytes, aad)
        encrypted_blob = nonce + ciphertext
        sha256_hash = hashlib.sha256(encrypted_blob).hexdigest()

        safe_name = os.path.basename(filename or "report.bin").replace(" ", "_")
        s3_key = f"patients/{patient_id}/{report_id}/{safe_name}.enc"

        self._backend.put_object(
            bucket=bucket,
            key=s3_key,
            body=encrypted_blob,
            metadata={
                "patient-id": str(patient_id),
                "report-id": str(report_id),
                "sha256": sha256_hash,
                "encryption-alg": ENCRYPTION_ALGORITHM,
                "residency": kms_region,
                "storage-region": s3_region,
            },
        )

        return EncryptedUploadResult(
            s3_bucket=bucket,
            s3_object_key=s3_key,
            s3_region=s3_region,
            sha256_hash=sha256_hash,
            encrypted_dek_b64=base64.b64encode(wrapped_dek).decode("ascii"),
            kms_key_id=resolved_key_id,
            nonce_b64=base64.b64encode(nonce).decode("ascii"),
            encryption_alg=ENCRYPTION_ALGORITHM,
            encrypted_size_bytes=len(encrypted_blob),
        )

    def fetch_and_decrypt(
        self,
        *,
        report_id: UUID,
        patient_id: UUID,
        s3_bucket: str,
        s3_object_key: str,
        s3_region: str,
        encrypted_dek_b64: str,
        content_type: str,
        expected_sha256: str,
    ) -> bytes:
        """Fetch ciphertext from S3/Neon, verify SHA-256 + GCM tag, unwrap DEK, and decrypt."""
        if s3_region not in ALLOWED_ENCRYPTED_STORAGE_REGIONS:
            raise ValueError(
                f"Refusing access to object outside approved encrypted storage regions "
                f"({sorted(ALLOWED_ENCRYPTED_STORAGE_REGIONS)})."
            )

        encrypted_blob = self._backend.get_object(bucket=s3_bucket, key=s3_object_key)
        actual_sha256 = hashlib.sha256(encrypted_blob).hexdigest()
        if not hmac.compare_digest(actual_sha256.lower(), expected_sha256.lower()):
            raise TamperDetectedError(
                f"SHA-256 mismatch: expected {expected_sha256}, computed {actual_sha256}."
            )

        if len(encrypted_blob) <= 12:
            raise TamperDetectedError("Encrypted object payload truncated.")

        wrapped_dek = base64.b64decode(encrypted_dek_b64)
        kms_region = (
            s3_region if s3_region in ALLOWED_INDIA_REGIONS else self._settings.AWS_REGION
        )
        dek = self._backend.decrypt_data_key(
            wrapped_dek=wrapped_dek,
            encryption_context=self._kms_context(
                patient_id=patient_id,
                report_id=report_id,
                region=kms_region,
            ),
        )

        nonce, ciphertext = encrypted_blob[:12], encrypted_blob[12:]
        aad = self._aad(
            patient_id=patient_id,
            report_id=report_id,
            content_type=content_type,
        )
        try:
            return AESGCM(dek).decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise TamperDetectedError(
                "AES-256-GCM authentication tag verification failed."
            ) from exc

    def verify_integrity(
        self,
        *,
        report_id: UUID,
        patient_id: UUID,
        s3_bucket: str,
        s3_object_key: str,
        s3_region: str,
        stored_sha256: str,
        encrypted_dek_b64: str | None = None,
        content_type: str = "application/octet-stream",
        on_chain_sha256: str | None = None,
        chain_tx_hash: str | None = None,
    ) -> IntegrityCheckResult:
        """Recompute S3 encrypted file SHA-256 and verify against DB / on-chain hash + GCM tag."""
        encrypted_blob = self._backend.get_object(bucket=s3_bucket, key=s3_object_key)
        recomputed_sha256 = hashlib.sha256(encrypted_blob).hexdigest()

        db_hash_matches = hmac.compare_digest(
            recomputed_sha256.lower(),
            stored_sha256.lower(),
        )
        chain_hash_matches = True
        if on_chain_sha256 is not None:
            chain_hash_matches = hmac.compare_digest(
                recomputed_sha256.lower(),
                on_chain_sha256.lower(),
            )

        gcm_tag_valid = True
        if encrypted_dek_b64 and len(encrypted_blob) > 12:
            try:
                wrapped_dek = base64.b64decode(encrypted_dek_b64)
                kms_region = (
                    s3_region
                    if s3_region in ALLOWED_INDIA_REGIONS
                    else self._settings.AWS_REGION
                )
                dek = self._backend.decrypt_data_key(
                    wrapped_dek=wrapped_dek,
                    encryption_context=self._kms_context(
                        patient_id=patient_id,
                        report_id=report_id,
                        region=kms_region,
                    ),
                )
                aad = self._aad(
                    patient_id=patient_id,
                    report_id=report_id,
                    content_type=content_type,
                )
                AESGCM(dek).decrypt(encrypted_blob[:12], encrypted_blob[12:], aad)
            except Exception:
                gcm_tag_valid = False
        elif encrypted_dek_b64:
            gcm_tag_valid = False

        verified = db_hash_matches and chain_hash_matches and gcm_tag_valid
        if verified:
            detail = "Encrypted object SHA-256 and AES-256-GCM tag match stored record."
        elif not db_hash_matches or not chain_hash_matches:
            detail = "Tamper detected: recomputed SHA-256 does not match stored/on-chain hash."
        else:
            detail = "Tamper detected: AES-256-GCM authentication tag failed."

        return IntegrityCheckResult(
            integrity_verified=verified,
            stored_sha256=stored_sha256.lower(),
            recomputed_sha256=recomputed_sha256.lower(),
            on_chain_sha256=on_chain_sha256.lower() if on_chain_sha256 else None,
            chain_tx_hash=chain_tx_hash,
            gcm_tag_valid=gcm_tag_valid,
            detail=detail,
        )

    def delete_encrypted_object(self, *, s3_bucket: str, s3_object_key: str) -> None:
        """Remove an encrypted report object from S3 for DPDP erasure compliance."""
        self._backend.delete_object(bucket=s3_bucket, key=s3_object_key)


_default_storage_service: EncryptedReportStorageService | None = None
_storage_lock = Lock()


def get_report_storage_service(
    settings: Annotated[Settings | None, Depends(get_settings)] = None,
) -> EncryptedReportStorageService:
    """FastAPI dependency returning KMS+S3 storage (LocalStack boto3 or local test backend)."""
    global _default_storage_service
    resolved = settings or get_settings()
    with _storage_lock:
        if _default_storage_service is None:
            has_external_endpoint = bool(
                resolved.AWS_ENDPOINT_URL or resolved.AWS_ENDPOINT_URL_S3
            )
            if resolved.APP_ENV == "test" and not has_external_endpoint:
                backend: KmsS3Backend = InMemoryKmsS3Backend()
            else:
                backend = Boto3KmsS3Backend(resolved)
            _default_storage_service = EncryptedReportStorageService(
                backend=backend,
                settings=resolved,
            )
        return _default_storage_service
