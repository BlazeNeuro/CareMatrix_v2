"""Pure radius progression and urgency timeout rules for request broadcasting."""

from app.models.request import RequestUrgency

RADIUS_STEPS_KM: tuple[float, ...] = (5.0, 10.0, 25.0, 50.0, 100.0)
MAX_RADIUS_KM: float = RADIUS_STEPS_KM[-1]

URGENCY_STARTING_RADIUS_KM: dict[RequestUrgency, float] = {
    RequestUrgency.CRITICAL: 10.0,
    RequestUrgency.MEDIUM: 5.0,
    RequestUrgency.LOW: 5.0,
}

URGENCY_TIMEOUT_SECONDS: dict[RequestUrgency, int] = {
    RequestUrgency.CRITICAL: 2 * 60,
    RequestUrgency.MEDIUM: 10 * 60,
    RequestUrgency.LOW: 30 * 60,
}


def get_starting_radius_km(urgency: RequestUrgency) -> float:
    """Return initial broadcast radius in kilometers for the given urgency."""
    return URGENCY_STARTING_RADIUS_KM[urgency]


def get_timeout_seconds(urgency: RequestUrgency) -> int:
    """Return timeout before expanding search radius for the given urgency."""
    return URGENCY_TIMEOUT_SECONDS[urgency]


def get_next_radius_km(current_radius_km: float) -> float | None:
    """Return the next radius step in km, or None if already at max radius."""
    for step in RADIUS_STEPS_KM:
        if step > current_radius_km:
            return step
    return None
