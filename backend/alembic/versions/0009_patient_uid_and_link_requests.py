"""Add 10-digit patient uid and patient_link_requests table.

Revision ID: 0009_patient_uid_and_links
Revises: 0008_neon_storage_region
Create Date: 2026-11-28 18:05:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009_patient_uid_and_links"
down_revision: str | None = "0008_neon_storage_region"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("patients", sa.Column("uid", sa.String(length=10), nullable=True))
    op.execute(
        """
        WITH numbered AS (
            SELECT id, (1000000000 + ROW_NUMBER() OVER (ORDER BY id))::text AS gen_uid
            FROM patients
            WHERE uid IS NULL
        )
        UPDATE patients p
        SET uid = n.gen_uid
        FROM numbered n
        WHERE p.id = n.id
        """
    )
    op.alter_column("patients", "uid", nullable=False)
    op.create_index(op.f("ix_patients_uid"), "patients", ["uid"], unique=True)

    op.create_table(
        "patient_link_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("purpose", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=255), nullable=False),
        sa.Column("requested_by_sub", sa.String(length=128), nullable=False),
        sa.Column("consent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["consent_id"],
            ["patient_consents.id"],
            name=op.f("fk_patient_link_requests_consent_id_patient_consents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_patient_link_requests_hospital_id_hospitals"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patients.id"],
            name=op.f("fk_patient_link_requests_patient_id_patients"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_link_requests")),
    )
    op.create_index(
        op.f("ix_patient_link_requests_hospital_id"),
        "patient_link_requests",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_link_requests_patient_id"),
        "patient_link_requests",
        ["patient_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_link_requests_status"),
        "patient_link_requests",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_patient_link_requests_status"), table_name="patient_link_requests")
    op.drop_index(op.f("ix_patient_link_requests_patient_id"), table_name="patient_link_requests")
    op.drop_index(op.f("ix_patient_link_requests_hospital_id"), table_name="patient_link_requests")
    op.drop_table("patient_link_requests")
    op.drop_index(op.f("ix_patients_uid"), table_name="patients")
    op.drop_column("patients", "uid")
