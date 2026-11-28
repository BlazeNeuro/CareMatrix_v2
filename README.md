# CareMatrix_v2 — MediLink Inter-Hospital Network

**MediLink** is a consent-first, India-resident (`ap-south-1`) platform connecting hospitals during urgent resource shortages (medicines, ICU beds, blood, and critical equipment) with progressive geospatial ring broadcasting, HL7 FHIR R4 encrypted medical reports, ABDM Sandbox integration, OAuth 2.0 / SMART on FHIR access control, and a gas-free Hyperledger Besu audit layer.

---

## Core Guarantees & Compliance

1. **Zero Health Data On-Chain:** Hyperledger Besu stores only `bytes32` UUID hashes, SHA-256 encrypted report digests, consent event proofs, and request lifecycle events. Encrypted diagnostic report blobs live off-chain in paid **Neon Object Storage** (`ap-southeast-1`, S3-compatible endpoint `AWS_ENDPOINT_URL_S3`, client-side AES-256-GCM wrapped by AWS KMS `ap-south-1`) and PostgreSQL + PostGIS.
2. **Pre-Acceptance Privacy:** Emergency broadcast requests exclude patient identity (`PatientCreate`/`CreateRequestPayload` forbids patient PII) until an accepting hospital is chosen and explicit DPDP consent is granted.
3. **DPDP Act 2023 & Paid Production Infrastructure:** Consent-based hospital access (`status=granted`, unexpired, revocable immediately), India KMS key custody (`ap-south-1` / `ap-south-2`), paid non-free compute & data tiers (AWS ECS Fargate + ElastiCache + Neon **Launch/Scale** Postgres & Object Storage with scale-to-zero disabled), patient data export, correction, right-to-erasure (off-chain Neon Object Storage/FHIR/PII wiped while preserving non-PII on-chain hashes), consent history, and a breach-notification runbook.

---

## Technology Stack

- **Backend API & Workers:** FastAPI (Python 3.12), SQLAlchemy 2.0 async, Alembic, PostgreSQL 16 + PostGIS (`GIST` spatial index & `ST_DWithin`), Redis, Celery + Beat
- **Hospital Dashboard:** Next.js App Router (`frontend/`), TypeScript, Tailwind CSS, Leaflet + OpenStreetMap, WebSockets, `openapi-fetch`, Vitest
- **Patient Android App:** Kotlin + Jetpack Compose (`mobile/`), MVVM, Hilt, Room offline cache, Retrofit/OkHttp, FCM, Hindi + English localization, Keycloak OAuth2 PKCE
- **Auth & Interoperability:** Keycloak 26.0 (`hospitals` and `patients` realms, OAuth 2.0 + PKCE `S256`), external HIS Client Credentials (`/oauth/token`, `/oauth/jwks.json`), SMART on FHIR scopes, `fhir.resources.R4B` (`Patient`, `Observation`, `DiagnosticReport`, `DocumentReference`), swappable ABDM Sandbox/Production adapter
- **Encrypted Storage & Secrets:** Client-side-style AES-256-GCM with per-report DEKs wrapped by **AWS KMS (`ap-south-1`)**, ciphertext blobs stored in paid **Neon Object Storage** (`ap-southeast-1` via `AWS_ENDPOINT_URL_S3` & `boto3`; LocalStack S3/KMS for local dev), AWS Secrets Manager
- **Permissioned Audit Chain:** 4-node Hyperledger Besu IBFT 2.0 network (`chainId: 1337`, zero gas fees), Solidity `0.8.24` + OpenZeppelin `AccessControl` & `ReentrancyGuard`, `web3.py` async retry queue, public verification endpoints (`/api/v1/verify/...`)
- **Observability, Load Testing & Paid IaC:** Prometheus (`/metrics`), Grafana dashboard & alert rules, Locust load test (`500` hospitals / `50` concurrent users), Terraform (`ap-south-1` ECS Fargate HA + Multi-AZ ElastiCache + KMS CMK paired with paid Neon Launch/Scale Postgres & Object Storage), GitHub Actions CI/CD

---

## Repository Structure

```text
.
├── backend/                  # FastAPI app, SQLAlchemy models, Alembic migrations (0001..0008), Celery, pytest suite
├── contracts/                # Hardhat Solidity contracts (HospitalRegistry, RequestLedger, ConsentRegistry, ReportRegistry)
├── docs/                     # Integration guide, threat model, DPDP breach runbook, pilot plan, go-live checklist
├── frontend/                 # Next.js Hospital Dashboard (live feed, request timeline/map, HIS developer onboarding, DPDP history)
├── infra/
│   ├── besu/                 # 4-node IBFT 2.0 genesis.json, static-nodes.json, and validator keys
│   ├── keycloak/             # Exported hospitals-realm.json & patients-realm.json
│   ├── localstack/           # LocalStack ap-south-1 S3 & KMS bootstrap script
│   ├── observability/        # Prometheus config, alert rules, and Grafana provisioning/dashboards
│   └── terraform/            # Paid AWS ap-south-1 ECS Fargate, ElastiCache, KMS, Secrets Manager + Neon Launch/Scale bindings
├── loadtest/                 # Locust benchmark (500 hospitals, 50 concurrent requests)
├── mobile/                   # Android Patient App (Kotlin + Jetpack Compose + Hilt + Room)
├── .github/workflows/        # CI/CD pipeline (lint, tests, audit scans, Hardhat, Next.js build, ECS deploy)
├── docker-compose.yml        # PostGIS, Redis, Keycloak, LocalStack, 4 Besu nodes, API, Prometheus, Grafana
└── .env.example              # Environment configuration template
```

---

## Quick Start (Local Development)

### 1. Environment & Core Infrastructure
```bash
cp .env.example .env
docker compose up -d postgres redis keycloak localstack
```

To also start the 4-node gas-free Hyperledger Besu IBFT 2.0 network and Prometheus/Grafana:
```bash
docker compose up -d besu-node1 besu-node2 besu-node3 besu-node4 prometheus grafana
```

### 2. Backend API (FastAPI + PostGIS + Celery)
```bash
cd backend
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/alembic upgrade head
venv/bin/uvicorn main:app --reload --port 8000
```

Run Celery worker & Beat scheduler (in separate shells):
```bash
cd backend
venv/bin/celery -A app.workers.celery_app worker --loglevel=info
venv/bin/celery -A app.workers.celery_app beat --loglevel=info
```

Run backend linting & test suite:
```bash
cd backend
venv/bin/ruff check .
venv/bin/pytest -v
```

### 3. Smart Contracts (Hardhat)
```bash
cd contracts
npm install
npx hardhat test
npx hardhat run scripts/deploy.ts --network besu
```

### 4. Hospital Dashboard (Next.js)
See [frontend/README.md](frontend/README.md) for environment setup, OpenAPI client generation, and running:
```bash
cd frontend
npm install
npm run dev
```

Verify lint, unit tests, and production build:
```bash
cd frontend
npm run lint && npm test && npm run build
```

### 5. Load Testing (Locust)
```bash
pip install -r loadtest/requirements.txt
locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --users 50 --spawn-rate 10 --run-time 2m --headless
```

---

## Documentation Index

- [Hospital IT Integration Guide (OAuth 2.0 Client Credentials + SMART on FHIR)](docs/INTEGRATION_GUIDE.md)
- [Blockchain Security & Threat Model](docs/BLOCKCHAIN_SECURITY_AND_THREAT_MODEL.md)
- [DPDP Security & Breach-Notification Runbook](docs/BREACH_NOTIFICATION_RUNBOOK.md)
- [Pilot Onboarding Plan (First 2 Hospitals)](docs/PILOT_ONBOARDING_PLAN.md)
- [Production Go-Live Checklist](docs/GO_LIVE_CHECKLIST.md)
- [Frontend Dashboard README](frontend/README.md)
