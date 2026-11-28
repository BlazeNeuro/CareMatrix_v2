"""Public on-chain proof verification endpoints (zero patient PII exposed)."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.audit_event import AuditEvent
from app.models.patient_report import PatientReport
from app.models.request import Request
from app.services.chain import (
    BesuChainClient,
    get_besu_chain_client,
    patient_id_to_hash_bytes32,
)

router = APIRouter()


def _get_optional_chain_client() -> BesuChainClient | None:
    """FastAPI dependency returning optional live BesuChainClient (None during chain outage)."""
    return get_besu_chain_client()


class AuditProofItem(BaseModel):
    """Non-PHI audit event entry and its anchored Besu transaction hash."""

    audit_event_id: UUID
    event_type: str
    chain_tx_hash: str | None
    chain_sync_status: str
    created_at: datetime


class PublicRequestProofOut(BaseModel):
    """Publicly verifiable on-chain proof for an emergency hospital request."""

    request_id: UUID
    origin_hospital_id: UUID
    status: str
    current_radius_km: float
    chain_reachable: bool
    verified_on_chain: bool
    request_ledger_address: str | None = None
    on_chain_proof: dict[str, Any] | None = None
    audit_trail: list[AuditProofItem]


class PublicReportProofOut(BaseModel):
    """Publicly verifiable cryptographic proof for an encrypted medical report (no PHI)."""

    report_id: UUID
    hospital_id: UUID
    s3_region: str
    sha256_hash: str
    owner_ref_hash: str
    chain_tx_hash: str | None
    chain_reachable: bool
    verified_on_chain: bool
    report_registry_address: str | None = None
    on_chain_proof: dict[str, Any] | None = None
    audit_trail: list[AuditProofItem]


@router.get("/request/{request_id}", response_model=PublicRequestProofOut)
async def verify_public_request_proof(
    request_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    chain_client: Annotated[BesuChainClient | None, Depends(_get_optional_chain_client)],
) -> PublicRequestProofOut:
    """Public endpoint returning on-chain RequestLedger proof and tx hashes (no PII)."""
    req = await db.get(Request, request_id)
    if req is None:
        raise HTTPException(status_code=404, detail="Request not found.")

    audits = (
        await db.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_type == "request", AuditEvent.entity_id == request_id)
            .order_by(AuditEvent.created_at.asc())
        )
    ).all()

    chain_reachable = False
    verified_on_chain = False
    on_chain_proof: dict[str, Any] | None = None
    ledger_addr = chain_client.addresses.request_ledger if chain_client else None

    if chain_client is not None:
        try:
            on_chain_proof = chain_client.get_request_proof(request_id)
            chain_reachable = True
            verified_on_chain = bool(on_chain_proof.get("exists"))
        except Exception:
            chain_reachable = False

    return PublicRequestProofOut(
        request_id=req.id,
        origin_hospital_id=req.hospital_id,
        status=req.status.value,
        current_radius_km=req.current_radius_km,
        chain_reachable=chain_reachable,
        verified_on_chain=verified_on_chain,
        request_ledger_address=ledger_addr,
        on_chain_proof=on_chain_proof,
        audit_trail=[
            AuditProofItem(
                audit_event_id=a.id,
                event_type=a.event_type,
                chain_tx_hash=a.chain_tx_hash,
                chain_sync_status=a.chain_sync_status,
                created_at=a.created_at,
            )
            for a in audits
        ],
    )


@router.get("/report/{report_id}", response_model=PublicReportProofOut)
async def verify_public_report_proof(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    chain_client: Annotated[BesuChainClient | None, Depends(_get_optional_chain_client)],
) -> PublicReportProofOut:
    """Public endpoint returning ReportRegistry SHA-256 anchor proof (zero PHI exposed)."""
    report = await db.get(PatientReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")

    audits = (
        await db.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_type == "report", AuditEvent.entity_id == report_id)
            .order_by(AuditEvent.created_at.asc())
        )
    ).all()

    owner_ref_hash = f"0x{patient_id_to_hash_bytes32(report.patient_id).hex()}"
    chain_reachable = False
    verified_on_chain = False
    on_chain_proof: dict[str, Any] | None = None
    registry_addr = chain_client.addresses.report_registry if chain_client else None

    if chain_client is not None:
        try:
            on_chain_proof = chain_client.get_report_proof(
                report.id,
                expected_sha256_hex=report.sha256_hash,
            )
            chain_reachable = True
            verified_on_chain = bool(
                on_chain_proof.get("exists") and on_chain_proof.get("hash_matches")
            )
        except Exception:
            chain_reachable = False

    return PublicReportProofOut(
        report_id=report.id,
        hospital_id=report.hospital_id,
        s3_region=report.s3_region,
        sha256_hash=report.sha256_hash,
        owner_ref_hash=owner_ref_hash,
        chain_tx_hash=report.chain_tx_hash,
        chain_reachable=chain_reachable,
        verified_on_chain=verified_on_chain,
        report_registry_address=registry_addr,
        on_chain_proof=on_chain_proof,
        audit_trail=[
            AuditProofItem(
                audit_event_id=a.id,
                event_type=a.event_type,
                chain_tx_hash=a.chain_tx_hash,
                chain_sync_status=a.chain_sync_status,
                created_at=a.created_at,
            )
            for a in audits
        ],
    )
