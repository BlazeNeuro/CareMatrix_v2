"""Add patient_reports, patient_consents, and patient_request_choices tables.

Revision ID: 0003_patient_portal_tables
Revises: 0002_request_notifications
Create Date: 2026-11-28 14:04:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_patient_portal_tables"
down_revision: str | None = "0002_request_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "patient_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("fhir_resource_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("report_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("s3_bucket", sa.String(length=255), nullable=False),
        sa.Column("s3_object_key", sa.String(length=512), nullable=False),
        sa.Column("s3_region", sa.String(length=32), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "s3_region IN ('ap-south-1', 'ap-south-2')",
            name=op.f("ck_patient_reports_india_data_residency_s3_region"),
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_patient_reports_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patients.id"],
            name=op.f("fk_patient_reports_patient_id_patients"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_reports")),
        sa.UniqueConstraint("s3_object_key", name=op.f("uq_patient_reports_s3_object_key")),
    )
    op.create_index(
        op.f("ix_patient_reports_hospital_id"),
        "patient_reports",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_reports_patient_id"),
        "patient_reports",
        ["patient_id"],
        unique=False,
    )

    op.create_table(
        "patient_consents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("purpose", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "granted",
                "revoked",
                "expired",
                name="consent_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_patient_consents_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patients.id"],
            name=op.f("fk_patient_consents_patient_id_patients"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_patient_consents_request_id_requests"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_consents")),
    )
    op.create_index(
        op.f("ix_patient_consents_hospital_id"),
        "patient_consents",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_consents_patient_id"),
        "patient_consents",
        ["patient_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_consents_request_id"),
        "patient_consents",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_consents_status"),
        "patient_consents",
        ["status"],
        unique=False,
    )

    op.create_table(
        "patient_request_choices",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chosen_hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chosen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["chosen_hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_patient_request_choices_chosen_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patients.id"],
            name=op.f("fk_patient_request_choices_patient_id_patients"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_patient_request_choices_request_id_requests"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_request_choices")),
        sa.UniqueConstraint("request_id", name=op.f("uq_patient_request_choices_request_id")),
    )
    op.create_index(
        op.f("ix_patient_request_choices_chosen_hospital_id"),
        "patient_request_choices",
        ["chosen_hospital_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_request_choices_patient_id"),
        "patient_request_choices",
        ["patient_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_patient_request_choices_patient_id"),
        table_name="patient_request_choices",
    )
    op.drop_index(
        op.f("ix_patient_request_choices_chosen_hospital_id"),
        table_name="patient_request_choices",
    )
    op.drop_table("patient_request_choices")

    op.drop_index(op.f("ix_patient_consents_status"), table_name="patient_consents")
    op.drop_index(op.f("ix_patient_consents_request_id"), table_name="patient_consents")
    op.drop_index(op.f("ix_patient_consents_patient_id"), table_name="patient_consents")
    op.drop_index(op.f("ix_patient_consents_hospital_id"), table_name="patient_consents")
    op.drop_table("patient_consents")

    op.drop_index(op.f("ix_patient_reports_patient_id"), table_name="patient_reports")
    op.drop_index(op.f("ix_patient_reports_hospital_id"), table_name="patient_reports")
    op.drop_table("patient_reports")
