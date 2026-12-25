"""Create music_jobs table with idempotency_key unique constraint.

Revision ID: 0001_create_music_jobs
Revises:
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_create_music_jobs"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "music_jobs",
        sa.Column("job_id", sa.String(length=64), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True, unique=True),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("requested_duration_s", sa.Float(), nullable=False),
        sa.Column("instrumental", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("requested_bpm", sa.Float(), nullable=True),
        sa.Column("requested_key", sa.String(length=64), nullable=True),
        sa.Column("callback_url", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("music_plan_json", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_objects_json", sa.JSON(), nullable=True),
        sa.Column("error_json", sa.JSON(), nullable=True),
        sa.Column("callback_status", sa.String(length=32), nullable=True),
        sa.Column("callback_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("callback_last_error", sa.Text(), nullable=True),
        sa.Column("worker_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_music_jobs_status", "music_jobs", ["status"])
    op.create_index("ix_music_jobs_created_at", "music_jobs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_music_jobs_created_at", table_name="music_jobs")
    op.drop_index("ix_music_jobs_status", table_name="music_jobs")
    op.drop_table("music_jobs")
