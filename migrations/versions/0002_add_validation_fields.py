"""Add processing_status and audio validation fields to music_jobs.

Revision ID: 0002_add_validation_fields
Revises: 0001_create_music_jobs
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_add_validation_fields"
down_revision = "0001_create_music_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("music_jobs", sa.Column("processing_status", sa.String(length=24), nullable=False, server_default="queued"))
    op.add_column("music_jobs", sa.Column("validation_status", sa.String(length=24), nullable=False, server_default="pending"))
    op.add_column("music_jobs", sa.Column("validation_passed", sa.Boolean(), nullable=True))
    op.add_column("music_jobs", sa.Column("validation_errors_json", sa.JSON(), nullable=True))
    op.add_column("music_jobs", sa.Column("validation_checks_json", sa.JSON(), nullable=True))
    op.add_column("music_jobs", sa.Column("warnings_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("music_jobs", "warnings_json")
    op.drop_column("music_jobs", "validation_checks_json")
    op.drop_column("music_jobs", "validation_errors_json")
    op.drop_column("music_jobs", "validation_passed")
    op.drop_column("music_jobs", "validation_status")
    op.drop_column("music_jobs", "processing_status")
