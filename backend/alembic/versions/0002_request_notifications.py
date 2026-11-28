"""Add request_notifications table for ring deduplication and idempotency.

Revision ID: 0002_request_notifications
Revises: 0001_initial_schema
Create Date: 2026-11-28 13:32:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_request_notifications"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "request_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("radius_km", sa.Float(), nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_request_notifications_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_request_notifications_request_id_requests"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_notifications")),
        sa.UniqueConstraint(
            "request_id",
            "hospital_id",
            name="uq_request_notifications_request_hospital",
        ),
    )
    op.create_index(
        op.f("ix_request_notifications_hospital_id"),
        "request_notifications",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_request_notifications_request_id"),
        "request_notifications",
        ["request_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_request_notifications_request_id"),
        table_name="request_notifications",
    )
    op.drop_index(
        op.f("ix_request_notifications_hospital_id"),
        table_name="request_notifications",
    )
    op.drop_table("request_notifications")
