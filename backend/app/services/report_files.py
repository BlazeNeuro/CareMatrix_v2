"""Shared validation and local-dev fallback helpers for PDF/image medical record files."""

from __future__ import annotations

import re
from pathlib import Path
from uuid import UUID

from botocore.exceptions import BotoCoreError
from fastapi import HTTPException

from app.core.config import Settings
from app.models.patient_report import PatientReport
from app.services.crypto_storage import EncryptedReportStorageService

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024

ALLOWED_ATTACHMENT_MIME_TYPES: frozenset[str] = frozenset(
    {
        "application/pdf",
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/webp",
        "image/gif",
    }
)

ALLOWED_ATTACHMENT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
    }
)

_MIME_BY_EXTENSION: dict[str, str] = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

_LOCAL_REPORTS_DIR = Path(__file__).resolve().parents[2] / ".local_reports"


def sanitize_filename(raw_name: str | None) -> str:
    """Keep attached filenames safe for local storage and Content-Disposition headers."""
    candidate = Path(raw_name or "medical-record.pdf").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", candidate).strip("._")
    return cleaned[:120] or "medical-record.pdf"


def validate_pdf_or_image(filename: str | None, content_type: str | None) -> tuple[str, str]:
    """Ensure uploaded clinical attachments are strictly PDF or image files."""
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    normalized_mime = (content_type or "").split(";", 1)[0].strip().lower()

    if (
        ext not in ALLOWED_ATTACHMENT_EXTENSIONS
        and normalized_mime not in ALLOWED_ATTACHMENT_MIME_TYPES
    ):
        raise HTTPException(
            status_code=400,
            detail="Only PDF and image files (PDF, JPG, PNG, WEBP, GIF) are allowed.",
        )

    if normalized_mime in ALLOWED_ATTACHMENT_MIME_TYPES:
        resolved_mime = "image/jpeg" if normalized_mime == "image/jpg" else normalized_mime
    else:
        resolved_mime = _MIME_BY_EXTENSION.get(ext, "application/octet-stream")

    if ext and ext not in ALLOWED_ATTACHMENT_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Only PDF and image files (PDF, JPG, PNG, WEBP, GIF) are allowed.",
        )

    return safe_name, resolved_mime


def local_report_file_path(patient_id: UUID, report_id: UUID, filename: str) -> Path:
    """Return bounded local attachment path for dev environments without LocalStack S3."""
    safe_name = sanitize_filename(filename)
    base = _LOCAL_REPORTS_DIR.resolve()
    target = (base / str(patient_id) / str(report_id) / safe_name).resolve()
    if not str(target).startswith(str(base) + "/"):
        raise HTTPException(status_code=400, detail="Invalid report filename.")
    return target


def persist_local_report_file(
    *,
    patient_id: UUID,
    report_id: UUID,
    filename: str,
    raw_bytes: bytes,
) -> None:
    """Write attachment bytes locally with owner-only file mode."""
    path = local_report_file_path(patient_id, report_id, filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw_bytes)
    path.chmod(0o600)


def load_report_file_bytes(
    *,
    report: PatientReport,
    storage: EncryptedReportStorageService,
    settings: Settings,
) -> tuple[bytes, str, str]:
    """Load report attachment bytes from S3/KMS when encrypted or local dev cache."""
    filename = sanitize_filename(report.original_filename)
    media_type = report.content_type or "application/octet-stream"

    if report.encrypted_dek_b64 and report.nonce_b64:
        try:
            content = storage.download_and_decrypt(
                patient_id=report.patient_id,
                report_id=report.id,
                s3_bucket=report.s3_bucket,
                s3_object_key=report.s3_object_key,
                s3_region=report.s3_region,
                stored_sha256=report.sha256_hash,
                encrypted_dek_b64=report.encrypted_dek_b64,
                nonce_b64=report.nonce_b64,
                content_type=report.content_type,
            )
            return content, media_type, filename
        except (BotoCoreError, ConnectionError, OSError):
            if settings.APP_ENV == "production":
                raise

    local_path = local_report_file_path(report.patient_id, report.id, filename)
    if not local_path.exists():
        raise HTTPException(
            status_code=404,
            detail="No PDF or image attachment found for this clinical report.",
        )
    return local_path.read_bytes(), media_type, filename
