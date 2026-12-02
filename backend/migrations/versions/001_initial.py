"""initial schema: runs, sightings, pg_trgm + fuzzystrmatch

Revision ID: 001
Revises:
Create Date: 2026-11-28
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")        # plate search: similarity + GIN
    op.execute("CREATE EXTENSION IF NOT EXISTS fuzzystrmatch")  # plate search: levenshtein

    op.create_table(
        "runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("camera_id", sa.Text(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("end_reason", sa.Text()),
        sa.Column("device", sa.Text(), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_runs_started_at", "runs", ["started_at"])

    op.create_table(
        "sightings",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_type", sa.Text(), nullable=False),
        sa.Column("det_conf", sa.REAL(), nullable=False),
        sa.Column("plate_text", sa.Text()),
        sa.Column("plate_norm", sa.Text()),
        sa.Column("plate_fuzzy", sa.Text()),
        sa.Column("plate_conf", sa.REAL()),
        sa.Column("color", sa.Text()),
        sa.Column("color_conf", sa.REAL()),
        sa.Column("shape", sa.Text()),
        sa.Column("crop_path", sa.Text()),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "track_id", name="uq_sightings_run_track"),
    )
    op.create_index("ix_sightings_last_seen", "sightings", [sa.text("last_seen DESC")])
    op.create_index("ix_sightings_vehicle_type", "sightings", ["vehicle_type"])
    op.create_index("ix_sightings_color", "sightings", ["color"])
    op.create_index("ix_sightings_run_id", "sightings", ["run_id"])
    op.create_index("ix_sightings_plate_fuzzy_trgm", "sightings", ["plate_fuzzy"],
                    postgresql_using="gin", postgresql_ops={"plate_fuzzy": "gin_trgm_ops"})


def downgrade() -> None:
    op.drop_table("sightings")
    op.drop_table("runs")
