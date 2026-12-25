"""Add separate stem_separation, source_presence, and vocal_compliance columns to music_jobs.

Revision ID: 0004_add_validation_breakdown
Revises: 0003_add_prompt_fidelity_fields
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_add_validation_breakdown"
down_revision = "0003_add_prompt_fidelity_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("music_jobs", sa.Column("stem_separation_passed", sa.Boolean(), nullable=True))
    op.add_column("music_jobs", sa.Column("source_presence_passed", sa.Boolean(), nullable=True))
    op.add_column("music_jobs", sa.Column("vocal_compliance_passed", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("music_jobs", "vocal_compliance_passed")
    op.drop_column("music_jobs", "source_presence_passed")
    op.drop_column("music_jobs", "stem_separation_passed")
