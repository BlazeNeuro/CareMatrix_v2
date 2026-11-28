"""Patient ORM model linked to 10-digit UID, Keycloak OIDC subject, ABHA ID, and DPDP state."""

import secrets
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def generate_patient_uid() -> str:
    """Generate a random 10-digit numeric patient UID (1000000000..9999999999)."""
    return str(secrets.randbelow(9_000_000_000) + 1_000_000_000)


class Patient(Base):
    """Registered patient in the MediLink system."""

    __tablename__ = "patients"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    uid: Mapped[str] = mapped_column(
        String(10),
        unique=True,
        nullable=False,
        index=True,
        default=generate_patient_uid,
    )
    abha_id: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        nullable=True,
    )
    abdm_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    keycloak_sub: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )
    erased_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
