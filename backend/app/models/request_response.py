"""RequestResponse ORM model tracking accepting or declining hospitals."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ResponseStatus(StrEnum):
    """Decision recorded by a responding hospital for an open request."""

    ACCEPTED = "accepted"
    DECLINED = "declined"


class RequestResponse(Base):
    """Response submitted by a nearby hospital to an emergency request."""

    __tablename__ = "request_responses"
    __table_args__ = (
        UniqueConstraint(
            "request_id",
            "responding_hospital_id",
            name="uq_request_responses_request_hospital",
        ),
        CheckConstraint(
            "eta_minutes IS NULL OR eta_minutes >= 0",
            name="non_negative_eta_minutes",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    responding_hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[ResponseStatus] = mapped_column(
        SAEnum(
            ResponseStatus,
            name="response_status",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
            native_enum=False,
        ),
        nullable=False,
    )
    eta_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    responded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
