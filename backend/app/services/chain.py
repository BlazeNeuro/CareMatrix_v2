"""Web3.py Hyperledger Besu audit synchronization service and resilient retry queue."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from web3 import HTTPProvider, Web3
from web3.contract import Contract
from web3.exceptions import Web3Exception

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.metrics import CHAIN_QUEUE_BACKLOG, CHAIN_SYNC_FAILURES_TOTAL
from app.models.audit_event import AuditEvent
from app.models.hospital import Hospital
from app.models.patient_consent import PatientConsent
from app.models.patient_report import PatientReport
from app.models.request import Request

logger = get_logger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_ARTIFACTS_DIR = _REPO_ROOT / "contracts" / "artifacts" / "contracts"


class ChainUnavailableError(Exception):
    """Raised internally when the Besu JSON-RPC endpoint is unreachable or errors."""


def uuid_to_bytes32(raw_id: UUID | str) -> bytes:
    """Hash a UUID deterministically into a pseudonymous 32-byte identifier."""
    return bytes(Web3.keccak(text=str(raw_id)))


def patient_id_to_hash_bytes32(patient_id: UUID | str) -> bytes:
    """Compute SHA-256 digest of a patient UUID so no raw patient ID goes on-chain."""
    return hashlib.sha256(str(patient_id).encode("utf-8")).digest()


def text_to_bytes32(value: str) -> bytes:
    """Hash arbitrary string label (e.g. consent purpose or reg no) to bytes32."""
    return bytes(Web3.keccak(text=value))


def load_contract_artifact(
    contract_name: str,
    artifacts_dir: Path = _DEFAULT_ARTIFACTS_DIR,
) -> tuple[list[dict[str, Any]], str]:
    """Load compiled Solidity ABI and bytecode from Hardhat artifact JSON."""
    artifact_path = artifacts_dir / f"{contract_name}.sol" / f"{contract_name}.json"
    if not artifact_path.exists():
        raise FileNotFoundError(
            f"Compiled Hardhat artifact missing at {artifact_path}. Run `npm test` in contracts/."
        )
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    return data["abi"], data["bytecode"]


@dataclass(slots=True)
class ContractAddresses:
    """Deployed MediLink smart contract addresses."""

    hospital_registry: str
    request_ledger: str
    consent_registry: str
    report_registry: str


def _tx_fee_params(w3: Web3) -> dict[str, int]:
    """Use zero gas price on gas-free Besu (zeroBaseFee=true) and auto fee elsewhere."""
    latest = w3.eth.get_block("latest")
    base_fee = int(latest.get("baseFeePerGas") or 0)
    return {"gasPrice": 0} if base_fee == 0 else {}


def deploy_medilink_contracts(
    w3: Web3,
    *,
    deployer_address: str | None = None,
    recorder_address: str | None = None,
    artifacts_dir: Path = _DEFAULT_ARTIFACTS_DIR,
) -> ContractAddresses:
    """Deploy all 4 MediLink audit contracts onto an in-memory or Besu gas-free EVM."""
    sender = deployer_address or w3.eth.accounts[0]
    recorder = recorder_address or sender
    fee_params = _tx_fee_params(w3)

    def _deploy(name: str, *ctor_args: Any) -> str:
        abi, bytecode = load_contract_artifact(name, artifacts_dir=artifacts_dir)
        factory = w3.eth.contract(abi=abi, bytecode=bytecode)
        tx_hash = factory.constructor(*ctor_args).transact({"from": sender, **fee_params})
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
        assert receipt.contractAddress is not None
        return receipt.contractAddress

    return ContractAddresses(
        hospital_registry=_deploy("HospitalRegistry", sender),
        request_ledger=_deploy("RequestLedger", sender, recorder),
        consent_registry=_deploy("ConsentRegistry", sender, recorder),
        report_registry=_deploy("ReportRegistry", sender, recorder),
    )


class BesuChainClient:
    """Web3.py client interacting with gas-free Besu IBFT 2.0 or EthereumTesterProvider."""

    def __init__(
        self,
        *,
        w3: Web3,
        addresses: ContractAddresses,
        signer_private_key: str | None = None,
        sender_address: str | None = None,
        artifacts_dir: Path = _DEFAULT_ARTIFACTS_DIR,
    ) -> None:
        self.w3 = w3
        self.addresses = addresses
        self._signer_key = signer_private_key
        if signer_private_key:
            self._account = w3.eth.account.from_key(signer_private_key)
            self.sender = self._account.address
        else:
            self._account = None
            self.sender = sender_address or (w3.eth.accounts[0] if w3.eth.accounts else None)

        self.hospital_registry = self._load(
            "HospitalRegistry", addresses.hospital_registry, artifacts_dir
        )
        self.request_ledger = self._load(
            "RequestLedger", addresses.request_ledger, artifacts_dir
        )
        self.consent_registry = self._load(
            "ConsentRegistry", addresses.consent_registry, artifacts_dir
        )
        self.report_registry = self._load(
            "ReportRegistry", addresses.report_registry, artifacts_dir
        )

    def _load(self, name: str, address: str, artifacts_dir: Path) -> Contract:
        abi, _ = load_contract_artifact(name, artifacts_dir=artifacts_dir)
        checksum = Web3.to_checksum_address(address)
        return self.w3.eth.contract(address=checksum, abi=abi)

    def is_connected(self) -> bool:
        """Return True if the JSON-RPC node answers block queries."""
        try:
            return bool(self.w3.is_connected())
        except Exception:
            return False

    def _send_contract_tx(self, fn_call: Any) -> str:
        """Submit a zero-gas transaction (signed locally if key provided) and return tx hash."""
        try:
            if not self.sender:
                raise ChainUnavailableError("No Besu sender address configured.")
            fee_params = _tx_fee_params(self.w3)
            if self._signer_key:
                nonce = self.w3.eth.get_transaction_count(self.sender)
                chain_id = self.w3.eth.chain_id
                tx = fn_call.build_transaction(
                    {
                        "from": self.sender,
                        "nonce": nonce,
                        "chainId": chain_id,
                        "gas": 500_000,
                        **fee_params,
                    }
                )
                signed = self.w3.eth.account.sign_transaction(tx, self._signer_key)
                raw_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
            else:
                raw_hash = fn_call.transact({"from": self.sender, **fee_params})

            receipt = self.w3.eth.wait_for_transaction_receipt(raw_hash, timeout=15)
            if receipt.status != 1:
                raise RuntimeError(f"Chain transaction reverted: {raw_hash.hex()}")
            tx_hex = raw_hash.hex()
            return tx_hex if tx_hex.startswith("0x") else f"0x{tx_hex}"
        except (Web3Exception, OSError, ConnectionError, TimeoutError, ValueError) as exc:
            raise ChainUnavailableError(f"Besu RPC error: {exc}") from exc

    def record_hospital_verified(self, hospital_id: UUID, registration_no: str) -> str:
        return self._send_contract_tx(
            self.hospital_registry.functions.addHospital(
                uuid_to_bytes32(hospital_id),
                text_to_bytes32(registration_no),
            )
        )

    def record_hospital_removed(self, hospital_id: UUID) -> str:
        return self._send_contract_tx(
            self.hospital_registry.functions.removeHospital(uuid_to_bytes32(hospital_id))
        )

    def record_request_raised(
        self,
        *,
        request_id: UUID,
        hospital_id: UUID,
        radius_km: int,
        timestamp: int,
    ) -> str:
        return self._send_contract_tx(
            self.request_ledger.functions.recordRequestRaised(
                uuid_to_bytes32(request_id),
                uuid_to_bytes32(hospital_id),
                int(radius_km),
                int(timestamp),
            )
        )

    def record_radius_expanded(
        self,
        *,
        request_id: UUID,
        hospital_id: UUID,
        new_radius_km: int,
        timestamp: int,
    ) -> str:
        return self._send_contract_tx(
            self.request_ledger.functions.recordRadiusExpanded(
                uuid_to_bytes32(request_id),
                uuid_to_bytes32(hospital_id),
                int(new_radius_km),
                int(timestamp),
            )
        )

    def record_request_accepted(
        self,
        *,
        request_id: UUID,
        responding_hospital_id: UUID,
        radius_km: int,
        timestamp: int,
    ) -> str:
        return self._send_contract_tx(
            self.request_ledger.functions.recordRequestAccepted(
                uuid_to_bytes32(request_id),
                uuid_to_bytes32(responding_hospital_id),
                int(radius_km),
                int(timestamp),
            )
        )

    def record_request_closed(
        self,
        *,
        request_id: UUID,
        hospital_id: UUID,
        timestamp: int,
    ) -> str:
        return self._send_contract_tx(
            self.request_ledger.functions.recordRequestClosed(
                uuid_to_bytes32(request_id),
                uuid_to_bytes32(hospital_id),
                int(timestamp),
            )
        )

    def record_consent_granted(
        self,
        *,
        consent_id: UUID,
        patient_id: UUID,
        hospital_id: UUID,
        purpose: str,
        expires_at_ts: int,
    ) -> str:
        return self._send_contract_tx(
            self.consent_registry.functions.grantConsent(
                uuid_to_bytes32(consent_id),
                patient_id_to_hash_bytes32(patient_id),
                uuid_to_bytes32(hospital_id),
                text_to_bytes32(purpose),
                int(expires_at_ts),
            )
        )

    def record_consent_revoked(self, *, consent_id: UUID) -> str:
        return self._send_contract_tx(
            self.consent_registry.functions.revokeConsent(uuid_to_bytes32(consent_id))
        )

    def record_report_registered(
        self,
        *,
        report_id: UUID,
        sha256_hex: str,
        patient_id: UUID,
        hospital_id: UUID,
        timestamp: int,
    ) -> str:
        return self._send_contract_tx(
            self.report_registry.functions.registerReport(
                uuid_to_bytes32(report_id),
                bytes.fromhex(sha256_hex),
                patient_id_to_hash_bytes32(patient_id),
                uuid_to_bytes32(hospital_id),
                int(timestamp),
            )
        )

    def get_request_proof(self, request_id: UUID) -> dict[str, Any]:
        """Read immutable RequestLedger proof from chain."""
        res = self.request_ledger.functions.getRequestProof(uuid_to_bytes32(request_id)).call()
        return {
            "exists": bool(res[0]),
            "origin_hospital_hash": f"0x{bytes(res[1]).hex()}",
            "accepted_hospital_hash": f"0x{bytes(res[2]).hex()}",
            "current_radius_km": int(res[3]),
            "closed": bool(res[4]),
            "event_count": int(res[5]),
            "last_updated_at": int(res[6]),
        }

    def get_report_proof(
        self,
        report_id: UUID,
        expected_sha256_hex: str | None = None,
    ) -> dict[str, Any]:
        """Read immutable ReportRegistry proof & hash match from chain."""
        res = self.report_registry.functions.getReport(uuid_to_bytes32(report_id)).call()
        hash_matches = None
        if expected_sha256_hex:
            hash_matches = bool(
                self.report_registry.functions.verifyReportHash(
                    uuid_to_bytes32(report_id),
                    bytes.fromhex(expected_sha256_hex),
                ).call()
            )
        return {
            "exists": bool(res[0]),
            "report_sha256": f"0x{bytes(res[1]).hex()}",
            "owner_ref_hash": f"0x{bytes(res[2]).hex()}",
            "hospital_hash": f"0x{bytes(res[3]).hex()}",
            "timestamp": int(res[4]),
            "hash_matches": hash_matches,
        }

    def get_consent_proof(self, consent_id: UUID) -> dict[str, Any]:
        """Read DPDP consent status from ConsentRegistry."""
        res = self.consent_registry.functions.getConsent(uuid_to_bytes32(consent_id)).call()
        active = bool(
            self.consent_registry.functions.isConsentActive(uuid_to_bytes32(consent_id)).call()
        )
        return {
            "exists": bool(res[0]),
            "patient_id_hash": f"0x{bytes(res[1]).hex()}",
            "hospital_hash": f"0x{bytes(res[2]).hex()}",
            "purpose_hash": f"0x{bytes(res[3]).hex()}",
            "granted_at": int(res[4]),
            "expires_at": int(res[5]),
            "revoked": bool(res[6]),
            "revoked_at": int(res[7]),
            "active": active,
        }


class ChainSyncService:
    """Asynchronous retry queue processor anchoring audit_events to Besu."""

    def __init__(
        self,
        *,
        chain_client: BesuChainClient | None,
        settings: Settings,
    ) -> None:
        self._client = chain_client
        self._settings = settings

    @property
    def client(self) -> BesuChainClient | None:
        return self._client

    async def _dispatch_single_event(
        self,
        db: AsyncSession,
        event: AuditEvent,
    ) -> str | None:
        """Anchor one AuditEvent onto the matching smart contract; return tx_hash or None."""
        assert self._client is not None
        ts = int(event.created_at.timestamp())
        payload = event.payload_json or {}

        if event.entity_type == "hospital":
            hosp = await db.get(Hospital, event.entity_id)
            if event.event_type == "hospital_verified" and hosp is not None:
                return self._client.record_hospital_verified(hosp.id, hosp.registration_no)
            if event.event_type == "hospital_removed":
                return self._client.record_hospital_removed(event.entity_id)
            return None

        if event.entity_type == "request":
            req = await db.get(Request, event.entity_id)
            if req is None:
                return None
            if event.event_type == "raised":
                radius = int(round(float(payload.get("radius_km", req.current_radius_km))))
                return self._client.record_request_raised(
                    request_id=req.id,
                    hospital_id=req.hospital_id,
                    radius_km=radius,
                    timestamp=ts,
                )
            if event.event_type == "radius_expanded":
                radius = int(round(float(payload.get("to_radius_km", req.current_radius_km))))
                return self._client.record_radius_expanded(
                    request_id=req.id,
                    hospital_id=req.hospital_id,
                    new_radius_km=radius,
                    timestamp=ts,
                )
            if event.event_type == "accepted":
                resp_hosp_id = UUID(str(payload["responding_hospital_id"]))
                radius = int(round(float(payload.get("radius_km", req.current_radius_km))))
                return self._client.record_request_accepted(
                    request_id=req.id,
                    responding_hospital_id=resp_hosp_id,
                    radius_km=radius,
                    timestamp=ts,
                )
            if event.event_type == "closed":
                return self._client.record_request_closed(
                    request_id=req.id,
                    hospital_id=req.hospital_id,
                    timestamp=ts,
                )
            return None

        if event.entity_type == "consent":
            consent = await db.get(PatientConsent, event.entity_id)
            if consent is None:
                return None
            if event.event_type == "consent_granted":
                return self._client.record_consent_granted(
                    consent_id=consent.id,
                    patient_id=consent.patient_id,
                    hospital_id=consent.hospital_id,
                    purpose=consent.purpose,
                    expires_at_ts=int(consent.expires_at.timestamp()),
                )
            if event.event_type == "consent_revoked":
                return self._client.record_consent_revoked(consent_id=consent.id)
            return None

        if event.entity_type == "report":
            report = await db.get(PatientReport, event.entity_id)
            if report is None:
                return None
            if event.event_type in ("report_encrypted_uploaded", "report_metadata_registered"):
                tx_hash = self._client.record_report_registered(
                    report_id=report.id,
                    sha256_hex=report.sha256_hash,
                    patient_id=report.patient_id,
                    hospital_id=report.hospital_id,
                    timestamp=int(report.report_date.timestamp()),
                )
                report.chain_tx_hash = tx_hash
                return tx_hash
            return None

        return None

    async def process_event(self, db: AsyncSession, event: AuditEvent) -> AuditEvent:
        """Attempt on-chain anchoring; enqueue exponential backoff retry on outage."""
        if event.chain_tx_hash is not None or event.chain_sync_status == "synced":
            return event

        now = datetime.now(UTC)
        if self._client is None:
            event.chain_attempts += 1
            delay = min(
                self._settings.CHAIN_RETRY_BASE_SECONDS * (2 ** (event.chain_attempts - 1)),
                3600,
            )
            event.chain_last_error = "Besu chain client disabled or unconfigured."
            event.chain_next_retry_at = now + timedelta(seconds=delay)
            if event.chain_attempts >= self._settings.CHAIN_RETRY_MAX_ATTEMPTS:
                event.chain_sync_status = "failed"
            await db.flush()
            return event

        try:
            tx_hash = await self._dispatch_single_event(db, event)
            if tx_hash:
                event.chain_tx_hash = tx_hash
                event.chain_sync_status = "synced"
                event.chain_last_error = None
                event.chain_next_retry_at = None
            else:
                event.chain_sync_status = "skipped"
                event.chain_last_error = None
                event.chain_next_retry_at = None
        except Exception as exc:
            CHAIN_SYNC_FAILURES_TOTAL.inc()
            event.chain_attempts += 1
            delay = min(
                self._settings.CHAIN_RETRY_BASE_SECONDS * (2 ** (event.chain_attempts - 1)),
                3600,
            )
            event.chain_last_error = str(exc)[:500]
            event.chain_next_retry_at = now + timedelta(seconds=delay)
            event.chain_sync_status = (
                "failed"
                if event.chain_attempts >= self._settings.CHAIN_RETRY_MAX_ATTEMPTS
                else "pending"
            )
            logger.warning(
                "chain_sync_retry_scheduled",
                audit_event_id=str(event.id),
                entity_type=event.entity_type,
                event_type=event.event_type,
                attempt=event.chain_attempts,
                error=event.chain_last_error,
            )

        await db.flush()
        return event

    async def process_pending_batch(
        self,
        db: AsyncSession,
        *,
        limit: int = 50,
    ) -> dict[str, int]:
        """Drain due pending audit_events through the retry queue."""
        now = datetime.now(UTC)
        rows = (
            await db.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.chain_sync_status == "pending",
                    or_(
                        AuditEvent.chain_next_retry_at.is_(None),
                        AuditEvent.chain_next_retry_at <= now,
                    ),
                )
                .order_by(AuditEvent.created_at.asc())
                .limit(limit)
            )
        ).all()

        counts = {"processed": 0, "synced": 0, "skipped": 0, "requeued": 0, "failed": 0}
        for event in rows:
            counts["processed"] += 1
            await self.process_event(db, event)
            if event.chain_sync_status == "synced":
                counts["synced"] += 1
            elif event.chain_sync_status == "skipped":
                counts["skipped"] += 1
            elif event.chain_sync_status == "failed":
                counts["failed"] += 1
            else:
                counts["requeued"] += 1

        pending_remaining = len(
            (
                await db.scalars(
                    select(AuditEvent.id).where(AuditEvent.chain_sync_status == "pending")
                )
            ).all()
        )
        CHAIN_QUEUE_BACKLOG.set(pending_remaining)
        await db.commit()
        return counts


_chain_service_lock = Lock()
_cached_chain_client: BesuChainClient | None = None


def _resolve_addresses(settings: Settings) -> ContractAddresses | None:
    if (
        settings.BESU_HOSPITAL_REGISTRY_ADDRESS
        and settings.BESU_REQUEST_LEDGER_ADDRESS
        and settings.BESU_CONSENT_REGISTRY_ADDRESS
        and settings.BESU_REPORT_REGISTRY_ADDRESS
    ):
        return ContractAddresses(
            hospital_registry=settings.BESU_HOSPITAL_REGISTRY_ADDRESS,
            request_ledger=settings.BESU_REQUEST_LEDGER_ADDRESS,
            consent_registry=settings.BESU_CONSENT_REGISTRY_ADDRESS,
            report_registry=settings.BESU_REPORT_REGISTRY_ADDRESS,
        )

    candidates = [
        Path(settings.BESU_DEPLOYMENTS_FILE) if settings.BESU_DEPLOYMENTS_FILE else None,
        _REPO_ROOT / "contracts" / "deployments.json",
    ]
    for path in candidates:
        if path and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            c = data.get("contracts", {})
            if all(
                k in c
                for k in (
                    "HospitalRegistry",
                    "RequestLedger",
                    "ConsentRegistry",
                    "ReportRegistry",
                )
            ):
                return ContractAddresses(
                    hospital_registry=c["HospitalRegistry"],
                    request_ledger=c["RequestLedger"],
                    consent_registry=c["ConsentRegistry"],
                    report_registry=c["ReportRegistry"],
                )
    return None


def get_besu_chain_client(settings: Settings | None = None) -> BesuChainClient | None:
    """Return configured BesuChainClient or None if Besu integration is disabled/unconfigured."""
    global _cached_chain_client
    resolved = settings or get_settings()
    if not resolved.BESU_ENABLED:
        return None
    with _chain_service_lock:
        if _cached_chain_client is None:
            addresses = _resolve_addresses(resolved)
            if addresses is None:
                return None
            w3 = Web3(HTTPProvider(resolved.BESU_RPC_URL, request_kwargs={"timeout": 5}))
            _cached_chain_client = BesuChainClient(
                w3=w3,
                addresses=addresses,
                signer_private_key=resolved.BESU_SIGNER_PRIVATE_KEY,
            )
        return _cached_chain_client


def get_chain_sync_service(settings: Settings | None = None) -> ChainSyncService:
    """Return ChainSyncService dependency wired to configured Besu client."""
    resolved = settings or get_settings()
    return ChainSyncService(
        chain_client=get_besu_chain_client(resolved),
        settings=resolved,
    )
