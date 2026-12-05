"""add issue_sheet_url and issue_sheet_secret to story_cms_configs

Revision ID: h8a9b0c1d2e3
Revises: g7a8b9c0d1e2
Create Date: 2026-12-05 16:35:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h8a9b0c1d2e3"
down_revision: Union[str, Sequence[str], None] = "g7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "story_cms_configs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("story_cms_configs")}
        if "issue_sheet_url" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("issue_sheet_url", sa.Text(), nullable=True),
            )
        if "issue_sheet_secret" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("issue_sheet_secret", sa.Text(), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "story_cms_configs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("story_cms_configs")}
        with op.batch_alter_table("story_cms_configs") as batch_op:
            if "issue_sheet_secret" in cols:
                batch_op.drop_column("issue_sheet_secret")
            if "issue_sheet_url" in cols:
                batch_op.drop_column("issue_sheet_url")
