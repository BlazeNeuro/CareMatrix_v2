# MediLink Production Go-Live Checklist

## 1. India Data Residency & DPDP Act 2023
- [ ] `APP_ENV=production`, `DATA_RESIDENCY_REGION=ap-south-1`, `AWS_REGION=ap-south-1` verified (`Settings` startup validator active).
- [ ] All Terraform AWS resources (ECS Fargate, RDS PostGIS, ElastiCache Redis, S3 bucket, KMS CMK, Secrets Manager) provisioned strictly in `ap-south-1`.
- [ ] S3 bucket public access blocked, SSE-KMS enabled, versioning enabled, automatic KMS key rotation enabled.
- [ ] `/api/v1/dpdp/export`, `/api/v1/dpdp/corrections`, `/api/v1/dpdp/erasure`, and `/api/v1/dpdp/consents/history` verified in staging.
- [ ] Breach-Notification Runbook (`docs/BREACH_NOTIFICATION_RUNBOOK.md`) reviewed with DPO and on-call SREs.

## 2. Authentication, TLS & Application Hardening
- [ ] `REQUIRE_TLS_ENDPOINTS=true`; ACM TLS 1.3 certificate attached to ALB; `KEYCLOAK_SERVER_URL`, `OAUTH_ISSUER_BASE_URL`, `ABDM_BASE_URL` strictly `https://`.
- [ ] `CORS_ORIGINS` locked to production dashboard domains (zero wildcard `*`).
- [ ] All runtime secrets stored in AWS Secrets Manager (`medilink/production/app-secrets`); none committed to `.env` or container images.
- [ ] `SecurityHardeningMiddleware` active (`HSTS`, `X-Frame-Options: DENY`, `CSP`, `Cache-Control: no-store`, XSS/SQLi input checks).
- [ ] `MAX_TOKEN_TTL_SECONDS=900` enforced across Keycloak `hospitals` & `patients` realms and `/oauth/token`.
- [ ] `/docs` and `/redoc` disabled automatically (`APP_ENV=production`).

## 3. Clinical FHIR R4, KMS Envelope Encryption & ABDM
- [ ] Client-side-style AES-256-GCM + AWS KMS CMK `GenerateDataKey`/`Decrypt` verified end-to-end against live KMS & S3 in `ap-south-1`.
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
