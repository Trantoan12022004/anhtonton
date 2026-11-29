"""add translate_to_en to studio_auto_jobs

Revision ID: e7f1a4c92b05
Revises: d4b8e291f6a3
Create Date: 2026-11-29 20:03:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "e7f1a4c92b05"
down_revision = "d4b8e291f6a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("studio_auto_jobs") as batch_op:
        batch_op.add_column(sa.Column("translate_to_en", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("studio_auto_jobs") as batch_op:
        batch_op.drop_column("translate_to_en")
