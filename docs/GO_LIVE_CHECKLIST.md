# MediLink Production Go-Live Checklist

## 1. Paid Architecture, Data Residency & DPDP Act 2023
- [ ] **Paid Production Tiers Only (Zero Free Tiers / Scale-to-Zero Disabled):** AWS ECS Fargate (`ecs_desired_count >= 2`), ElastiCache Multi-AZ (`cache.t4g.small+`), and Neon **Launch/Scale** (`NEON_PLAN=scale`, auto-suspend disabled).
- [ ] `APP_ENV=production`, `DATA_RESIDENCY_REGION=ap-south-1`, `AWS_REGION=ap-south-1` verified (`Settings` startup validator active).
- [ ] Paid AWS Mumbai (`ap-south-1`) Terraform stack provisioned: ECS Fargate, ElastiCache Redis (TLS + KMS), KMS CMK (annual key rotation), Secrets Manager, ALB + ACM TLS 1.3.
- [ ] Paid **Neon Postgres + Neon Object Storage** (`ap-southeast-1`, closest Neon region to India) provisioned on `scale`/`launch` with `STORAGE_PROVIDER=neon`, `ALLOW_NEON_SINGAPORE_RESIDENCY=true`, and branch-scoped `AWS_ENDPOINT_URL_S3` (`https://*.aws.neon.tech`).
- [ ] Client-side AES-256-GCM DEK wrapping stays strictly in **AWS KMS `ap-south-1`** so only encrypted ciphertexts (never plaintext PHI or unencrypted keys) reside in Neon Object Storage (`ap-southeast-1`).
- [ ] `/api/v1/dpdp/export`, `/api/v1/dpdp/corrections`, `/api/v1/dpdp/erasure` (deletes Neon Object Storage blobs via `delete_object`), and `/api/v1/dpdp/consents/history` verified in staging.
- [ ] Breach-Notification Runbook (`docs/BREACH_NOTIFICATION_RUNBOOK.md`) reviewed with DPO and on-call SREs.

## 2. Authentication, TLS & Application Hardening
- [ ] `REQUIRE_TLS_ENDPOINTS=true`; ACM TLS 1.3 certificate attached to ALB; `KEYCLOAK_SERVER_URL`, `OAUTH_ISSUER_BASE_URL`, `ABDM_BASE_URL` strictly `https://`.
- [ ] `CORS_ORIGINS` locked to production dashboard domains (zero wildcard `*`).
- [ ] All runtime secrets stored in AWS Secrets Manager (`medilink/production/app-secrets`); none committed to `.env` or container images.
- [ ] `SecurityHardeningMiddleware` active (`HSTS`, `X-Frame-Options: DENY`, `CSP`, `Cache-Control: no-store`, XSS/SQLi input checks).
- [ ] `MAX_TOKEN_TTL_SECONDS=900` enforced across Keycloak `hospitals` & `patients` realms and `/oauth/token`.
- [ ] `/docs` and `/redoc` disabled automatically (`APP_ENV=production`).

## 3. Clinical FHIR R4, KMS Envelope Encryption & ABDM
- [ ] Client-side-style AES-256-GCM + AWS KMS CMK `GenerateDataKey`/`Decrypt` (`ap-south-1`) verified end-to-end against **Neon Object Storage** (`AWS_ENDPOINT_URL_S3` in `ap-southeast-1`).
- [ ] Encrypted report `GET /api/v1/reports/{id}/verify` confirms `integrity_verified: true` & `gcm_tag_valid: true`.
- [ ] `POST /patient/auth/login` OTP dev placeholder disabled (`403` in `APP_ENV=production`); Android app uses Keycloak `patients` PKCE.
- [ ] `ABDMAdapter` tested in `sandbox` and production Gateway credentials staged in Secrets Manager.

## 4. Permissioned Blockchain Audit Layer (Hyperledger Besu IBFT 2.0)
- [ ] 4 Besu validator nodes healthy (`eth_blockNumber` advancing every 2s, `--min-gas-price=0`, `zeroBaseFee: true`).
- [ ] `HospitalRegistry`, `RequestLedger`, `ConsentRegistry`, `ReportRegistry` deployed and recorder addresses configured via `AccessControl`.
- [ ] Celery Beat running `flush_pending_chain_events_task`; verified zero PHI in any on-chain event or `audit_events` payload.
- [ ] Public proof endpoints (`/api/v1/verify/request/{id}`, `/api/v1/verify/report/{id}`) tested online and during simulated Besu outage.

## 5. Observability, Load Benchmark & CI/CD
- [ ] Prometheus scraping `/metrics` cleanly; Grafana dashboard (`medilink-overview`) live.
- [ ] Alert rules configured and tested for `MediLinkFailedBroadcastsHigh`, `MediLinkChainQueueBacklogHigh`, `MediLinkReportTamperDetected`, and `MediLinkApi5xxSpike`.
- [ ] Locust benchmark executed (`500` hospitals, `50` concurrent requests) and p95 broadcast latency meets SLA.
- [ ] GitHub Actions CI/CD passing (`ruff`, `pytest`, `pip-audit`, `hardhat test`, `next lint/vitest/build`, `npm audit`).
