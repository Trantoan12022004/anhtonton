"""add meta safety settings to autopost and clamp analytics interval

Revision ID: a1b2c3d4e5f6
Revises: f8c2b910e314
Create Date: 2026-12-01 18:25:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "f8c2b910e314"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "auto_post_settings" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("auto_post_settings")}
        if "comment_delay_min_seconds" not in existing_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "comment_delay_min_seconds",
                    sa.Integer(),
                    nullable=False,
                    server_default="30",
                ),
            )
        if "comment_delay_max_seconds" not in existing_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "comment_delay_max_seconds",
                    sa.Integer(),
                    nullable=False,
                    server_default="60",
                ),
            )
        if "max_posts_per_token_per_hour" not in existing_cols:
            op.add_column(
                "auto_post_settings",
                sa.Column(
                    "max_posts_per_token_per_hour",
                    sa.Integer(),
                    nullable=False,
                    server_default="8",
                ),
            )
        op.execute(
            "UPDATE auto_post_settings SET delay_min_seconds = 60 WHERE delay_min_seconds < 45"
        )
        op.execute(
            "UPDATE auto_post_settings SET delay_max_seconds = 120 WHERE delay_max_seconds < 90"
        )

    if "analytics_settings" in tables:
        op.execute(
            "UPDATE analytics_settings SET sync_interval_minutes = 60 WHERE sync_interval_minutes < 60"
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "auto_post_settings" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("auto_post_settings")}
        with op.batch_alter_table("auto_post_settings") as batch_op:
            if "max_posts_per_token_per_hour" in existing_cols:
                batch_op.drop_column("max_posts_per_token_per_hour")
            if "comment_delay_max_seconds" in existing_cols:
                batch_op.drop_column("comment_delay_max_seconds")
            if "comment_delay_min_seconds" in existing_cols:
                batch_op.drop_column("comment_delay_min_seconds")
