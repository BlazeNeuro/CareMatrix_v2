"""PatientLinkRequest ORM model for hospital-to-patient 10-digit UID confirmation."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class LinkRequestStatus(StrEnum):
    """Lifecycle states of a hospital link request sent to a patient's mobile app."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    EXPIRED = "expired"


class PatientLinkRequest(Base):
    """Hospital link request triggered by entering a patient's 10-digit UID."""

    __tablename__ = "patient_link_requests"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    patient_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("patients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[LinkRequestStatus] = mapped_column(
        SAEnum(
            LinkRequestStatus,
            name="link_request_status",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
            native_enum=False,
        ),
        nullable=False,
        default=LinkRequestStatus.PENDING,
        index=True,
    )
    purpose: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="clinical_care_and_reports",
    )
    scope: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="fhir:Patient,Observation,DiagnosticReport,DocumentReference",
    )
    requested_by_sub: Mapped[str] = mapped_column(String(128), nullable=False)
    consent_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("patient_consents.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
