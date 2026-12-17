"""SMART on FHIR scope catalog and hierarchical wildcard evaluator."""

from enum import StrEnum


class SmartScope(StrEnum):
    """Canonical SMART on FHIR scopes enforced across MediLink endpoints."""

    PATIENT_PATIENT_READ = "patient/Patient.read"
    PATIENT_PATIENT_WRITE = "patient/Patient.write"
    PATIENT_OBSERVATION_READ = "patient/Observation.read"
    PATIENT_OBSERVATION_WRITE = "patient/Observation.write"
    PATIENT_DIAGNOSTIC_REPORT_READ = "patient/DiagnosticReport.read"
    PATIENT_DIAGNOSTIC_REPORT_WRITE = "patient/DiagnosticReport.write"
    PATIENT_DOCUMENT_REFERENCE_READ = "patient/DocumentReference.read"
    PATIENT_DOCUMENT_REFERENCE_WRITE = "patient/DocumentReference.write"
    PATIENT_CONSENT_READ = "patient/Consent.read"
    PATIENT_CONSENT_WRITE = "patient/Consent.write"
    PATIENT_REQUEST_READ = "patient/Request.read"
    PATIENT_REQUEST_WRITE = "patient/Request.write"
    HOSPITAL_REQUEST_READ = "hospital/Request.read"
    HOSPITAL_REQUEST_WRITE = "hospital/Request.write"
    SYSTEM_ALL_READ = "system/*.read"
    SYSTEM_ALL_WRITE = "system/*.write"


ALL_SMART_SCOPES: frozenset[str] = frozenset(scope.value for scope in SmartScope)


def validate_requested_scopes(scopes: list[str]) -> list[str]:
    """Validate that every requested scope belongs to the supported SMART catalog."""
    invalid = [s for s in scopes if s not in ALL_SMART_SCOPES]
    if invalid:
        raise ValueError(
            f"Unsupported SMART on FHIR scope(s): {invalid}. "
            f"Allowed: {sorted(ALL_SMART_SCOPES)}"
        )
    return list(dict.fromkeys(scopes))


def _single_scope_matches(granted: str, required: str) -> bool:
    """Evaluate exact or SMART wildcard matching between a granted and required scope."""
    if granted == required:
        return True
    if "/" not in granted or "/" not in required or "." not in granted or "." not in required:
        return False

    g_ctx, g_rest = granted.split("/", 1)
    r_ctx, r_rest = required.split("/", 1)
    g_res, g_access = g_rest.split(".", 1)
    r_res, r_access = r_rest.split(".", 1)

    access_ok = g_access == r_access or g_access == "*"
    if not access_ok:
        return False

    if g_ctx == r_ctx and (g_res == r_res or g_res == "*"):
        return True

    # system/*.read or system/*.write grants cross-system resource access for external HIS
    if g_ctx == "system" and g_res == "*":
        return True

    return False


def has_any_required_scope(
    granted_scopes: set[str],
    required_scopes: tuple[str, ...],
) -> bool:
    """Return True if at least one required SMART scope is satisfied."""
    if not required_scopes:
        return True
    return any(
        _single_scope_matches(granted, required)
        for granted in granted_scopes
        for required in required_scopes
    )
