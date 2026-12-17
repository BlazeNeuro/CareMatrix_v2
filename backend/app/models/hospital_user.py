"""HospitalUser ORM model linking hospital staff/admins to Keycloak subjects."""

from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import Enum as SAEnum
from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class HospitalUserRole(StrEnum):
    """Roles for authenticated hospital personnel."""

    ADMIN = "admin"
    STAFF = "staff"


class HospitalUser(Base):
    """Authorized user belonging to a registered hospital."""

    __tablename__ = "hospital_users"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    role: Mapped[HospitalUserRole] = mapped_column(
        SAEnum(
            HospitalUserRole,
            name="hospital_user_role",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
            native_enum=False,
        ),
        nullable=False,
        default=HospitalUserRole.STAFF,
    )
    keycloak_sub: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )
