"""Inter-hospital Request ORM model without patient identity fields."""

from datetime import UTC, datetime
from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ResourceType(str, Enum):
    """Supported medical resource categories for inter-hospital requests."""

    MEDICINE = "medicine"
    BED = "bed"
    BLOOD = "blood"
    EQUIPMENT = "equipment"


class RequestUrgency(str, Enum):
    """Urgency tiers governing broadcast priority and radius expansion."""

    LOW = "low"
    MEDIUM = "medium"
    CRITICAL = "critical"


class RequestStatus(str, Enum):
    """Lifecycle states of an inter-hospital resource request."""

    OPEN = "open"
    ACCEPTED = "accepted"
    CLOSED = "closed"
    EXPIRED = "expired"


class Request(Base):
    """Hospital resource request broadcast to nearby hospitals without patient PII."""

    __tablename__ = "requests"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint("current_radius_km > 0", name="positive_radius_km"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    resource_type: Mapped[ResourceType] = mapped_column(
        SAEnum(
            ResourceType,
            name="resource_type",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
            native_enum=False,
        ),
        nullable=False,
    )
    resource_name: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    urgency: Mapped[RequestUrgency] = mapped_column(
        SAEnum(
            RequestUrgency,
            name="request_urgency",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
            native_enum=False,
        ),
        nullable=False,
        default=RequestUrgency.MEDIUM,
    )
    status: Mapped[RequestStatus] = mapped_column(
        SAEnum(
            RequestStatus,
            name="request_status",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
            native_enum=False,
        ),
        nullable=False,
        default=RequestStatus.OPEN,
        index=True,
    )
    current_radius_km: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
