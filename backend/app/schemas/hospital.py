"""Hospital response schemas including PostGIS spatial query results."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class HospitalOut(BaseModel):
    """Public hospital representation without sensitive user credentials."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    registration_no: str
    address: str
    verified: bool
    contact: str
    latitude: float
    longitude: float
    created_at: datetime


class HospitalNearbyOut(HospitalOut):
    """Hospital paired with geodesic distance in kilometers from query point."""

    distance_km: float
