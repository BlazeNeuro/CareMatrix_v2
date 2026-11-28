"""Allow Neon Object Storage ap-southeast-1 encrypted blobs in patient_reports.

Revision ID: 0008_neon_storage_region
Revises: 0007_dpdp_erasure_and_abdm
Create Date: 2026-11-28 15:20:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_neon_storage_region"
down_revision: str | None = "0007_dpdp_erasure_and_abdm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_patient_reports_india_data_residency_s3_region"),
        "patient_reports",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_patient_reports_india_data_residency_s3_region"),
        "patient_reports",
        "s3_region IN ('ap-south-1', 'ap-south-2', 'ap-southeast-1')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_patient_reports_india_data_residency_s3_region"),
        "patient_reports",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_patient_reports_india_data_residency_s3_region"),
        "patient_reports",
        "s3_region IN ('ap-south-1', 'ap-south-2')",
    )
