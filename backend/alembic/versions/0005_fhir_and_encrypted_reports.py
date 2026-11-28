"""Add fhir_resources table and AES-256-GCM / KMS envelope columns to patient_reports.

Revision ID: 0005_fhir_and_encrypted_reports
Revises: 0004_oauth_clients
Create Date: 2026-11-28 14:32:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_fhir_and_encrypted_reports"
down_revision: str | None = "0004_oauth_clients"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("patient_reports", sa.Column("encrypted_dek_b64", sa.Text(), nullable=True))
    op.add_column(
        "patient_reports",
        sa.Column("kms_key_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "patient_reports",
        sa.Column(
            "encryption_alg",
            sa.String(length=32),
            nullable=False,
            server_default="AES-256-GCM",
        ),
    )
    op.add_column(
        "patient_reports",
        sa.Column("nonce_b64", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "patient_reports",
        sa.Column(
            "content_type",
            sa.String(length=128),
            nullable=False,
            server_default="application/octet-stream",
        ),
    )
    op.add_column(
        "patient_reports",
        sa.Column("original_filename", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "patient_reports",
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
    )
    op.add_column(
        "patient_reports",
        sa.Column("chain_tx_hash", sa.String(length=128), nullable=True),
    )

    op.create_table(
        "fhir_resources",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("fhir_id", sa.String(length=64), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=64), nullable=True),
        sa.Column("code", sa.String(length=128), nullable=True),
        sa.Column("category", sa.String(length=128), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resource_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patients.id"],
            name=op.f("fk_fhir_resources_patient_id_patients"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_fhir_resources_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["patient_reports.id"],
            name=op.f("fk_fhir_resources_report_id_patient_reports"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fhir_resources")),
        sa.UniqueConstraint("resource_type", "fhir_id", name="uq_fhir_type_id"),
    )
    op.create_index(
        op.f("ix_fhir_resources_resource_type"),
        "fhir_resources",
        ["resource_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_fhir_id"),
        "fhir_resources",
        ["fhir_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_patient_id"),
        "fhir_resources",
        ["patient_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_hospital_id"),
        "fhir_resources",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_report_id"),
        "fhir_resources",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_status"),
        "fhir_resources",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_code"),
        "fhir_resources",
        ["code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_category"),
        "fhir_resources",
        ["category"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fhir_resources_effective_at"),
        "fhir_resources",
        ["effective_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("fhir_resources")
    for col in (
        "chain_tx_hash",
        "file_size_bytes",
        "original_filename",
        "content_type",
        "nonce_b64",
        "encryption_alg",
        "kms_key_id",
        "encrypted_dek_b64",
    ):
        op.drop_column("patient_reports", col)
