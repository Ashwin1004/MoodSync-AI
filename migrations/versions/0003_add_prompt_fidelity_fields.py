"""Add prompt-fidelity and instrument-presence validation columns to music_jobs.

Revision ID: 0003_add_prompt_fidelity_fields
Revises: 0002_add_validation_fields
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_add_prompt_fidelity_fields"
down_revision = "0002_add_validation_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("music_jobs", sa.Column("technical_validation_passed", sa.Boolean(), nullable=True))
    op.add_column("music_jobs", sa.Column("prompt_fidelity_passed", sa.Boolean(), nullable=True))
    op.add_column("music_jobs", sa.Column("requested_instruments_json", sa.JSON(), nullable=True))
    op.add_column("music_jobs", sa.Column("detected_instruments_json", sa.JSON(), nullable=True))
    op.add_column("music_jobs", sa.Column("missing_required_instruments_json", sa.JSON(), nullable=True))
    op.add_column("music_jobs", sa.Column("instrument_presence_checks_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("music_jobs", "instrument_presence_checks_json")
    op.drop_column("music_jobs", "missing_required_instruments_json")
    op.drop_column("music_jobs", "detected_instruments_json")
    op.drop_column("music_jobs", "requested_instruments_json")
    op.drop_column("music_jobs", "prompt_fidelity_passed")
    op.drop_column("music_jobs", "technical_validation_passed")
