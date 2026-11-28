# MediLink Permissioned Blockchain Audit Layer: Architecture & Threat Model

## 1. Gas-Free 4-Node Hyperledger Besu IBFT 2.0 Setup

Local development deploys a **4-validator Istanbul BFT 2.0 (IBFT 2.0)** permissioned consortium (`besu-node1` through `besu-node4`) in `docker-compose.yml`:

- **Consensus & Fault Tolerance:** 4 validators tolerate `f = 1` Byzantine/offline validator (`3f + 1 = 4`) with 2-second block finality.
- **Gas-Free Configuration:**
  - `infra/besu/genesis.json` sets `"londonBlock": 0` and `"zeroBaseFee": true` (EIP-1559 zero base fee).
  - All 4 Besu validator containers launch with `--min-gas-price=0`.
  - Transactions submitted by `web3.py` (`BesuChainClient`) and Hardhat (`scripts/deploy.ts`) specify `gasPrice: 0` so no hospital or audit worker pays transaction fees.

---

## 2. Smart Contract Security Controls

All contracts live in `contracts/contracts/` (`Solidity 0.8.24` + OpenZeppelin 5.1):

1. **Role-Based Access Control (`AccessControl`):**
   - `HospitalRegistry`: only `DEFAULT_ADMIN_ROLE` can call `addHospital` and `removeHospital`.
   - `RequestLedger`: only `RECORDER_ROLE` can emit `RequestRaised`, `RadiusExpanded`, `RequestAccepted`, and `RequestClosed`.
   - `ConsentRegistry`: only `CONSENT_RECORDER_ROLE` can record `grantConsent` and `revokeConsent`.
   - `ReportRegistry`: only `REPORT_RECORDER_ROLE` can anchor report hashes via `registerReport` (and duplicates cannot overwrite an existing `reportId`).
2. **Zero PII / Zero PHI On-Chain:**
   - Only `bytes32` UUID hashes (`keccak256`), `patientIdHash` (`SHA-256(patient_uuid)`), `purposeHash`, radius integers, timestamps, and encrypted S3 `reportSha256` digests are stored on-chain.
   - No patient names, phone numbers, ABHA IDs, S3 URLs, clinical observations, or plaintext report data ever cross the chain boundary.
3. **Reentrancy Safety (`ReentrancyGuard`):**
   - Every state-changing external entrypoint across all 4 contracts carries `nonReentrant` alongside checks-effects-events ordering.
4. **Resilience During Chain Outages:**
   - `audit_events` persists in PostgreSQL inside the core application transaction; `ChainSyncService` processes events asynchronously via a durable retry queue (`chain_sync_status`, `chain_attempts`, exponential backoff `chain_next_retry_at`). If Besu goes offline, hospital emergency broadcasts, consents, and report uploads proceed uninterrupted and backfill automatically once Besu recovers.

---

## 3. Threat Model

### What the Permissioned Blockchain Guarantees
1. **Tamper-Evidence of Historical Audit Trails:** Once an `audit_event`, consent grant/revocation, or encrypted report SHA-256 hash is finalized in an IBFT 2.0 block across >=3 of 4 nodes, neither a rogue DBA nor a single compromised hospital node can silently rewrite timestamps, backdate a consent grant, or swap a historical PDF without breaking the hash proof on `/api/v1/verify/report/{report_id}` and `/api/v1/reports/{report_id}/verify`.
2. **Multi-Party Transparency & Non-Repudiation:** Participating hospitals and regulators running validator/observer nodes share an independently verifiable chronological log of emergency requests (`RequestRaised` -> `RadiusExpanded` -> `RequestAccepted` -> `RequestClosed`) and access/consent timelines (`chain_tx_hash`).
3. **Immutability Against Single-Hospital Deletion:** Deleting rows in one local database cannot erase previously anchored `RequestLedger`, `ConsentRegistry`, or `ReportRegistry` events already replicated across the IBFT 2.0 validator quorum.

### What the Blockchain Does NOT Guarantee
1. **Truthfulness / Clinical Accuracy of Off-Chain Inputs (The Oracle Problem):** The chain proves *when* a hospital or signer submitted a record or hash and *that* it has not changed since, **not** that the underlying claim is true in the physical world (e.g., whether a hospital actually had Cisplatin in stock when clicking Accept, or whether an uploaded PDF lab result was fabricated before encryption).
2. **Confidentiality or Deletion of Already-Exfiltrated Data:** Although no PHI is placed on-chain, if an authorized hospital downloads a decrypted report under valid consent and saves a local copy, revoking consent later prevents *future* API/KMS reads but cannot remotely erase bytes already copied outside MediLink.
3. **Availability of Off-Chain Ciphertext in S3:** `ReportRegistry` stores only the 32-byte SHA-256 digest (`reportSha256`). If the S3 bucket object or KMS CMK in `ap-south-1` were destroyed or deleted, the chain proves the report once existed and matched hash `H`, but cannot reconstruct the report file itself.
4. **Compromise of `RECORDER_ROLE` / Admin Keys:** If the backend recorder private key or validator majority (>=2 of 4 validators colliding/down) is compromised, an attacker could halt block production (`>1` validator down) or anchor maliciously crafted hashes going forward until keys are rotated and roles revoked via `AccessControl`.
