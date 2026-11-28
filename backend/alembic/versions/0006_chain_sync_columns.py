"""Add durable Besu retry queue columns to audit_events.

Revision ID: 0006_chain_sync_columns
Revises: 0005_fhir_and_encrypted_reports
Create Date: 2026-11-28 14:43:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_chain_sync_columns"
down_revision: str | None = "0005_fhir_and_encrypted_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column(
            "chain_sync_status",
            sa.String(length=24),
            nullable=False,
            server_default="pending",
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column(
            "chain_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column("chain_next_retry_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "audit_events",
        sa.Column("chain_last_error", sa.Text(), nullable=True),
    )
    op.create_index(
        op.f("ix_audit_events_chain_sync_status"),
        "audit_events",
        ["chain_sync_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_events_chain_next_retry_at"),
        "audit_events",
        ["chain_next_retry_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_events_chain_next_retry_at"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_chain_sync_status"), table_name="audit_events")
    for col in (
        "chain_last_error",
        "chain_next_retry_at",
        "chain_attempts",
        "chain_sync_status",
    ):
        op.drop_column("audit_events", col)
