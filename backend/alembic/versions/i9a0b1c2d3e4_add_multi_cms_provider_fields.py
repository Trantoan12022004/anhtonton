"""add multi_cms provider fields to story_cms_configs

Revision ID: i9a0b1c2d3e4
Revises: h8a9b0c1d2e3
Create Date: 2026-12-05 18:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i9a0b1c2d3e4"
down_revision: Union[str, Sequence[str], None] = "h8a9b0c1d2e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "story_cms_configs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("story_cms_configs")}
        if "cms_provider" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("cms_provider", sa.String(32), nullable=False, server_default="feji"),
            )
        if "cms_login_email" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("cms_login_email", sa.String(255), nullable=True),
            )
        if "encrypted_cms_password" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("encrypted_cms_password", sa.Text(), nullable=True),
            )
        if "masked_cms_password" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("masked_cms_password", sa.String(64), nullable=True),
            )
        if "cms_target_site_id" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("cms_target_site_id", sa.String(64), nullable=True),
            )
        if "cms_publish_status" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column(
                    "cms_publish_status", sa.String(32), nullable=False, server_default="published"
                ),
            )
        if "cms_studio_chapter_mode" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column(
                    "cms_studio_chapter_mode",
                    sa.String(32),
                    nullable=False,
                    server_default="per_chapter_linked",
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "story_cms_configs" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("story_cms_configs")}
        with op.batch_alter_table("story_cms_configs") as batch_op:
            for col_name in (
                "cms_studio_chapter_mode",
                "cms_publish_status",
                "cms_target_site_id",
                "masked_cms_password",
                "encrypted_cms_password",
                "cms_login_email",
                "cms_provider",
            ):
                if col_name in cols:
                    batch_op.drop_column(col_name)
