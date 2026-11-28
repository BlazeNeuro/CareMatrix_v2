"""Add abdm_verified and erased_at columns to patients for ABDM & DPDP erasure.

Revision ID: 0007_dpdp_erasure_and_abdm
Revises: 0006_chain_sync_columns
Create Date: 2026-11-28 14:49:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_dpdp_erasure_and_abdm"
down_revision: str | None = "0006_chain_sync_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "patients",
        sa.Column("abdm_verified", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "patients",
        sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("patients", "erased_at")
    op.drop_column("patients", "abdm_verified")
