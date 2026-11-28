"""Initial Phase 1 schema with PostGIS GIST index and MediLink core tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-28 13:20:00
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "hospitals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("registration_no", sa.String(length=128), nullable=False),
        sa.Column(
            "location",
            geoalchemy2.types.Geography(
                geometry_type="POINT",
                srid=4326,
                spatial_index=False,
                from_text="ST_GeogFromText",
                name="geography",
                nullable=False,
            ),
            nullable=False,
        ),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("contact", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hospitals")),
        sa.UniqueConstraint("registration_no", name=op.f("uq_hospitals_registration_no")),
    )
    op.create_index(
        "ix_hospitals_location_gist",
        "hospitals",
        ["location"],
        unique=False,
        postgresql_using="gist",
    )

    op.create_table(
        "hospital_users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            sa.Enum("admin", "staff", name="hospital_user_role", native_enum=False),
            nullable=False,
        ),
        sa.Column("keycloak_sub", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_hospital_users_hospital_id_hospitals"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hospital_users")),
        sa.UniqueConstraint("email", name=op.f("uq_hospital_users_email")),
        sa.UniqueConstraint("keycloak_sub", name=op.f("uq_hospital_users_keycloak_sub")),
    )
    op.create_index(
        op.f("ix_hospital_users_hospital_id"),
        "hospital_users",
        ["hospital_id"],
        unique=False,
    )

    op.create_table(
        "patients",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("abha_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("keycloak_sub", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patients")),
        sa.UniqueConstraint("abha_id", name=op.f("uq_patients_abha_id")),
        sa.UniqueConstraint("keycloak_sub", name=op.f("uq_patients_keycloak_sub")),
    )

    op.create_table(
        "requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "resource_type",
            sa.Enum(
                "medicine",
                "bed",
                "blood",
                "equipment",
                name="resource_type",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("resource_name", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column(
            "urgency",
            sa.Enum(
                "low",
                "medium",
                "critical",
                name="request_urgency",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "open",
                "accepted",
                "closed",
                "expired",
                name="request_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("current_radius_km", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_requests_positive_quantity")),
        sa.CheckConstraint(
            "current_radius_km > 0",
            name=op.f("ck_requests_positive_radius_km"),
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_requests_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requests")),
    )
    op.create_index(op.f("ix_requests_hospital_id"), "requests", ["hospital_id"], unique=False)
    op.create_index(op.f("ix_requests_status"), "requests", ["status"], unique=False)

    op.create_table(
        "request_responses",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("responding_hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "accepted",
                "declined",
                name="response_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("eta_minutes", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "eta_minutes IS NULL OR eta_minutes >= 0",
            name=op.f("ck_request_responses_non_negative_eta_minutes"),
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["requests.id"],
            name=op.f("fk_request_responses_request_id_requests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["responding_hospital_id"],
            ["hospitals.id"],
            name=op.f("fk_request_responses_responding_hospital_id_hospitals"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_responses")),
        sa.UniqueConstraint(
            "request_id",
            "responding_hospital_id",
            name="uq_request_responses_request_hospital",
        ),
    )
    op.create_index(
        op.f("ix_request_responses_request_id"),
        "request_responses",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_request_responses_responding_hospital_id"),
        "request_responses",
        ["responding_hospital_id"],
        unique=False,
    )

    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("chain_tx_hash", sa.String(length=66), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_entity_id"),
        "audit_events",
        ["entity_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_events_entity_type"),
        "audit_events",
        ["entity_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_events_event_type"),
        "audit_events",
        ["event_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_events_event_type"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_entity_type"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_entity_id"), table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_index(
        op.f("ix_request_responses_responding_hospital_id"),
        table_name="request_responses",
    )
    op.drop_index(
        op.f("ix_request_responses_request_id"),
        table_name="request_responses",
    )
    op.drop_table("request_responses")

    op.drop_index(op.f("ix_requests_status"), table_name="requests")
    op.drop_index(op.f("ix_requests_hospital_id"), table_name="requests")
    op.drop_table("requests")

    op.drop_table("patients")

    op.drop_index(op.f("ix_hospital_users_hospital_id"), table_name="hospital_users")
    op.drop_table("hospital_users")

    op.drop_index("ix_hospitals_location_gist", table_name="hospitals")
    op.drop_table("hospitals")
