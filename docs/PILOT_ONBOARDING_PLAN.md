# MediLink Pilot Onboarding Plan (First 2 Delhi-NCR Hospitals)

## Objective
Onboard the first 2 partner hospitals (**Hospital A: AIIMS Delhi Trauma & Oncology Wing** and **Hospital B: Safdarjung Regional Medical Centre**) over a 4-week controlled clinical pilot on paid **AWS ECS Fargate (`ap-south-1`) + Paid Neon Scale Postgres & Object Storage (`ap-southeast-1`)**.

---

## Week 1: Legal, DPDP & Security Sign-Off
- Execute Data Processing Agreements (DPA) compliant with **DPDP Act 2023** (`ap-south-1` AWS KMS key custody; only client-side AES-256-GCM encrypted report blobs stored in Neon Object Storage `ap-southeast-1`; zero free tiers / auto-suspend disabled).
- Appoint Hospital Data Protection Liaison + IT Point of Contact at each site.
- Register both hospitals' verified coordinates and emergency desk contacts in PostgreSQL + anchor verification via `HospitalRegistry.addHospital(...)` on Besu.

## Week 2: Identity, HIS Credentials & ABDM Sandbox Dry-Run
- Provision hospital admins and duty staff in Keycloak realm **`hospitals`** with `hospital_id` attribute mappers and PKCE (`medilink-dashboard`).
- Hospital A & B admins log into `/developer` -> register HIS/EMR bridge via Client Credentials (`system/*.read`, `hospital/Request.write`, `patient/DiagnosticReport.write`).
- Run 20 synthetic ABHA verifications & Consent Manager artefact round-trips against `ABDM_MODE=sandbox`.

## Week 3: Shadow Drills, Load & Failure Injection
- Run synthetic emergency requests (`Cisplatin 50mg`, `O-Negative RBC`, `ICU Bed`) in staging (`critical` 10 km -> `medium`/`low` ring expansion) verifying WebSocket sound alerts, MSG91 SMS, and FCM delivery.
- Execute **Locust load benchmark** (`500` hospitals, `50` concurrent requests) and confirm p95 broadcast latency < 300ms.
- Conduct controlled **Besu node outage drill** (stop 1 validator -> IBFT continues; stop 2 validators -> verify core request API returns `201` uninterrupted and backfills on restart).

## Week 4: Production Cutover & Hypercare (2 Hospitals Live)
- Switch ABDM adapter (`ABDM_MODE=production` if NHA production whitelist granted, or continue sandbox-bridged pilot), enable Grafana alerts on Slack/PagerDuty, and monitor live broadcasts 24x7 for 14 days before expanding to hospitals #3–#20 across Delhi-NCR.
