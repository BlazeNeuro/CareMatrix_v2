"""Unit tests for radius progression, urgency timeouts, and request schema validation."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.request import RequestUrgency, ResourceType
from app.models.request_response import ResponseStatus
from app.schemas.request import CreateRequestPayload, RespondRequestPayload
from app.services.radius import (
    RADIUS_STEPS_KM,
    get_next_radius_km,
    get_starting_radius_km,
    get_timeout_seconds,
)


def test_starting_radius_by_urgency() -> None:
    """Critical requests start at 10 km; medium and low start at 5 km."""
    assert get_starting_radius_km(RequestUrgency.CRITICAL) == 10.0
    assert get_starting_radius_km(RequestUrgency.MEDIUM) == 5.0
    assert get_starting_radius_km(RequestUrgency.LOW) == 5.0


def test_timeout_seconds_by_urgency() -> None:
    """Timeouts match 2 min (critical), 10 min (medium), and 30 min (low)."""
    assert get_timeout_seconds(RequestUrgency.CRITICAL) == 120
    assert get_timeout_seconds(RequestUrgency.MEDIUM) == 600
    assert get_timeout_seconds(RequestUrgency.LOW) == 1800


def test_radius_step_progression_stops_at_max() -> None:
    """Radius expands strictly along 5 -> 10 -> 25 -> 50 -> 100 km and then returns None."""
    assert RADIUS_STEPS_KM == (5.0, 10.0, 25.0, 50.0, 100.0)
    assert get_next_radius_km(5.0) == 10.0
    assert get_next_radius_km(10.0) == 25.0
    assert get_next_radius_km(25.0) == 50.0
    assert get_next_radius_km(50.0) == 100.0
    assert get_next_radius_km(100.0) is None
    assert get_next_radius_km(150.0) is None


def test_create_request_payload_forbids_patient_identity_fields() -> None:
    """Rule #2: Request creation schema rejects unexpected patient identity fields."""
    with pytest.raises(ValidationError):
        CreateRequestPayload(
            hospital_id=uuid4(),
            resource_type=ResourceType.MEDICINE,
            resource_name="Paclitaxel 100mg",
            quantity=2,
            urgency=RequestUrgency.CRITICAL,
            patient_name="Hidden PII",
        )


def test_respond_payload_requires_eta_on_accept() -> None:
    """Accepting a request requires eta_minutes; declining does not."""
    with pytest.raises(ValidationError, match="eta_minutes"):
        RespondRequestPayload(
            responding_hospital_id=uuid4(),
            status=ResponseStatus.ACCEPTED,
        )

    declined = RespondRequestPayload(
        responding_hospital_id=uuid4(),
        status=ResponseStatus.DECLINED,
        note="Out of stock",
    )
    assert declined.eta_minutes is None
