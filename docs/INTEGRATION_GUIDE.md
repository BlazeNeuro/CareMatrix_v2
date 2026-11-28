# MediLink Hospital IT Integration Guide (OAuth 2.0 Client Credentials + SMART on FHIR)

Integrate your Hospital Information System (HIS), EMR, or Pharmacy ERP with MediLink in **5 steps**.

All MediLink API compute and AWS KMS key custody remain strictly inside India (`ap-south-1` / `ap-south-2`), while AES-256-GCM encrypted report ciphertexts may reside in paid **Neon Object Storage** (`ap-southeast-1`, never unencrypted) in compliance with India's **DPDP Act 2023**.

---

## Step 1: Register Your External HIS Client (Hospital Admin)

A **Hospital Admin** signed in to the MediLink Dashboard (`/developer` -> **HIS Keys**) registers an application with the least-privilege SMART on FHIR scopes required, or calls the Developer Onboarding API with a Keycloak admin Bearer token (`hospitals` realm):

```bash
curl -sS -X POST "https://api.medilink.in/api/v1/developer/clients" \
  -H "Authorization: Bearer ${HOSPITAL_ADMIN_JWT}" \
  -H "Content-Type: application/json" \
  -d '{
    "app_name": "Bahmni EMR Bridge",
    "allowed_scopes": [
      "system/*.read",
      "hospital/Request.read",
      "hospital/Request.write",
      "patient/DiagnosticReport.write"
    ]
  }'
```

**Response (`201 Created`):**

Save `client_id` and `client_secret` immediately — `client_secret` is hashed using PBKDF2-HMAC-SHA256 on the server and **never shown again**:

```json
{
  "id": "b1f2c3d4-...",
  "hospital_id": "a9e8d7c6-...",
  "app_name": "Bahmni EMR Bridge",
  "client_id": "ml_his_4a9f0c1d2b3e4f5a",
  "secret_prefix": "ml_sec_Q9wX7vP",
  "allowed_scopes": [
    "system/*.read",
    "hospital/Request.read",
    "hospital/Request.write",
    "patient/DiagnosticReport.write"
  ],
  "is_active": true,
  "secret_version": 1,
  "client_secret": "ml_sec_Q9wX7vP..."
}
```

---

## Step 2: Obtain a Short-Lived Access Token (`Client Credentials`)

Exchange your `client_id` and `client_secret` at `/oauth/token` using `grant_type=client_credentials`. Requested scopes must be a subset of your registered `allowed_scopes`.

```bash
TOKEN_RESPONSE=$(curl -sS -X POST "https://api.medilink.in/oauth/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "grant_type=client_credentials" \
  -d "client_id=ml_his_4a9f0c1d2b3e4f5a" \
  -d "client_secret=${MEDILINK_CLIENT_SECRET}" \
  -d "scope=system/*.read hospital/Request.write patient/DiagnosticReport.write")

export ACCESS_TOKEN=$(echo "${TOKEN_RESPONSE}" | jq -r '.access_token')
```

- **Token format:** RS256-signed JWT (`aud="medilink-backend"`), verifiable against `GET /oauth/jwks.json`.
- **Expiry rule:** Tokens expire in **15 minutes (`900` seconds max)**. Cache the token and request a fresh one ~60 seconds before expiry.
- **Rate limit:** `/oauth/token` enforces **20 requests/minute** per `(client_id, IP)` (`429 Too Many Requests` + `Retry-After`).

---

## Step 3: Call MediLink APIs with SMART on FHIR Scopes

Pass `Authorization: Bearer ${ACCESS_TOKEN}` on every request. API routes allow up to **120 requests/minute** per subject/client.

### A. Poll Open Emergency Requests Near Your Hospital (`hospital/Request.read` or `system/*.read`)

```bash
curl -sS "https://api.medilink.in/api/v1/requests?status=open&for_hospital_id=${YOUR_HOSPITAL_UUID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}"
```

### B. Accept or Raise a Resource Request (`hospital/Request.write` or `system/*.write`)

> **Rule:** Never include patient identity fields (`patient_name`, `phone`, `abha_id`, etc.) when raising a request.

```bash
curl -sS -X POST "https://api.medilink.in/api/v1/requests" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "hospital_id": "'"${YOUR_HOSPITAL_UUID}"'",
    "resource_type": "medicine",
    "resource_name": "Cisplatin 50mg Injection",
    "quantity": 4,
    "urgency": "critical"
  }'
```

### C. Register Encrypted Report Metadata (`patient/DiagnosticReport.write`)

Requires active **DPDP consent** granted by the patient and an approved encrypted storage region (`ap-south-1`, `ap-south-2`, or `ap-southeast-1` for Neon Object Storage):

```bash
curl -sS -X POST "https://api.medilink.in/patient/reports" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_id": "'"${PATIENT_UUID}"'",
    "hospital_id": "'"${YOUR_HOSPITAL_UUID}"'",
    "fhir_resource_type": "DiagnosticReport",
    "title": "Oncology CBC Panel",
    "summary": "ANC 1,520/uL; Hemoglobin 11.2 g/dL",
    "report_date": "2026-11-28T09:00:00Z",
    "s3_bucket": "medilink-reports-ap-south-1",
    "s3_object_key": "patients/'"${PATIENT_UUID}"'/cbc-2026-11-28.fhir.enc",
    "s3_region": "ap-south-1",
    "sha256_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
  }'
```

---

## Step 4: SMART on FHIR Scope Matrix

| Endpoint | Required Role(s) | Accepted SMART Scopes |
| --- | --- | --- |
| `GET /api/v1/hospitals`, `/nearby` | `hospital_admin`, `hospital_staff`, `external_his` | `hospital/Request.read` or `system/*.read` |
| `GET /api/v1/requests`, `/requests/{id}` | `hospital_admin`, `hospital_staff`, `external_his` | `hospital/Request.read` or `system/*.read` |
| `POST /api/v1/requests`, `/respond`, `/close` | `hospital_admin`, `hospital_staff`, `external_his` | `hospital/Request.write` or `system/*.write` |
| `GET /patient/reports`, `/reports/{id}` | `patient`, `hospital_staff`, `hospital_admin`, `external_his` | `patient/DiagnosticReport.read`, `patient/Observation.read`, or `system/*.read` |
| `POST /patient/reports` | `hospital_staff`, `hospital_admin`, `external_his` | `patient/DiagnosticReport.write` or `system/*.write` |
| `GET /patient/consents`, `DELETE /patient/consents` | `patient` | `patient/Consent.read` / `patient/Consent.write` |
| `/api/v1/developer/clients*` | `hospital_admin` | Authenticated admin JWT (`hospitals` realm) |

---

## Step 5: Rotate Secrets & Revoke Compromised Clients

Hospital Admins should rotate secrets every 90 days (which immediately invalidates the previous secret) or revoke a compromised integration:

```bash
# Rotate client secret (returns new client_secret once; increments secret_version)
curl -sS -X POST "https://api.medilink.in/api/v1/developer/clients/ml_his_4a9f0c1d2b3e4f5a/rotate" \
  -H "Authorization: Bearer ${HOSPITAL_ADMIN_JWT}"

# Revoke client permanently (all subsequent /oauth/token calls return 401)
curl -sS -X DELETE "https://api.medilink.in/api/v1/developer/clients/ml_his_4a9f0c1d2b3e4f5a" \
  -H "Authorization: Bearer ${HOSPITAL_ADMIN_JWT}"
```

Every registration, token grant, denial, secret rotation, revocation, and rate-limit event is recorded in `audit_events` for security compliance.
