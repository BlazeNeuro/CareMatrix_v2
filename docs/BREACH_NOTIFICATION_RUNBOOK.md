# MediLink Security & DPDP Breach-Notification Runbook

**Compliance Authorities:** CERT-In (6-hour mandate under IT Act s.70B), Data Protection Board of India (DPDP Act 2023 Sec 8(6)), and affected Data Principals.

---

## 1. Detection & Triage (T+0 to T+30 minutes)
1. **Alert Triggers:**
   - Prometheus alert `MediLinkReportTamperDetected` (`medilink_tamper_detected_total > 0`)
   - Unexpected spike in `medilink_consent_denied_total` or `auth_jwt_rejected` in `audit_events`
   - CloudTrail / GuardDuty anomaly in AWS `ap-south-1` (KMS decrypt spike outside ECS task role) or anomalous **Neon Object Storage** (`AWS_ENDPOINT_URL_S3`) access in Neon Console audit logs
2. **Initial Classification (Incident Commander + DPO):**
   - Confirm whether **Personal Health Information (PHI)**, **KMS-wrapped DEKs**, or **OAuth2 signing keys / credentials** were exposed.
   - Open an immutable incident log outside the compromised environment.

## 2. Immediate Containment (T+30 to T+120 minutes)
1. **Revoke Compromised Credentials:**
   - External HIS clients: `DELETE /api/v1/developer/clients/{client_id}` (returns `401` immediately on `/oauth/token`).
   - Keycloak sessions: revoke active refresh tokens in `hospitals` & `patients` realms and rotate realm RSA keys (JWKS automatically switches to new `kid`).
   - KMS & Storage: attach deny policy on suspected IAM principal for AWS KMS `ap-south-1` without deleting CloudTrail logs, and revoke compromised Neon branch storage credentials (`nak_live_...`) via Neon Console / `neon credentials revoke`.
2. **Preserve Forensic Evidence:**
   - Create a Neon instant point-in-time branch snapshot (`neon branches create`), export `audit_events`, and query `/api/v1/verify/report/{report_id}` against Hyperledger Besu IBFT 2.0 `ReportRegistry` to identify exact tamper window.

## 3. Mandatory Statutory Notifications (T+2 to T+6 hours)
1. **CERT-In Notification (Within 6 Hours of Awareness):**
   - Submit incident report to `incident@cert-in.org.in` covering incident type, affected `ap-south-1` infrastructure scope, IOCs, and containment actions.
2. **Data Protection Board of India & Data Principals (Without Delay per DPDP Act 2023):**
   - Notify Data Protection Board of India with nature of personal data breach, likely impact, and mitigation taken.
   - Dispatch individual notifications (SMS via MSG91 + push via FCM + in-app alert) to affected patients explaining what occurred, mitigation steps, and how to invoke erasure (`POST /api/v1/dpdp/erasure`) or consent revocation (`DELETE /api/v1/patient/consents/{id}`).

## 4. Recovery & Post-Mortem (T+24 to T+72 hours)
- Re-key affected S3 objects with fresh KMS CMK data keys (`GenerateDataKey`), verify all `sha256_hash` values against `ReportRegistry`, and conduct post-incident review with both pilot hospitals' DPOs.
