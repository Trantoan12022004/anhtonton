"""add bm admin center tables

Revision ID: f8c2b910e314
Revises: e7f1a4c92b05
Create Date: 2026-11-29 23:25:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "f8c2b910e314"
down_revision = "e7f1a4c92b05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())

    if "fb_bm_connections" not in existing_tables:
        op.create_table(
            "fb_bm_connections",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.Column("business_id", sa.String(length=64), nullable=False),
            sa.Column("business_name", sa.String(length=255), nullable=False),
            sa.Column("admin_fb_user_id", sa.String(length=64), nullable=False),
            sa.Column("admin_fb_user_name", sa.String(length=255), nullable=False),
            sa.Column("admin_role", sa.String(length=32), nullable=False, server_default="ADMIN"),
            sa.Column("primary_app_id", sa.String(length=64), nullable=True),
            sa.Column("primary_app_name", sa.String(length=255), nullable=True),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("encrypted_token", sa.Text(), nullable=False),
            sa.Column("masked_token", sa.String(length=64), nullable=False),
            sa.Column("granted_scopes_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
            sa.Column("is_locked", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("lock_reason", sa.Text(), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("business_id"),
        )
        op.create_index("ix_fb_bm_connections_business_id", "fb_bm_connections", ["business_id"], unique=True)
        op.create_index("ix_fb_bm_connections_token_hash", "fb_bm_connections", ["token_hash"], unique=False)
        op.create_index("ix_fb_bm_connections_is_locked", "fb_bm_connections", ["is_locked"], unique=False)

    if "fb_bm_apps" not in existing_tables:
        op.create_table(
            "fb_bm_apps",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("bm_id", sa.Integer(), nullable=False),
            sa.Column("fb_app_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("ownership_type", sa.String(length=32), nullable=False, server_default="owned"),
            sa.Column("link", sa.Text(), nullable=True),
            sa.Column("icon_url", sa.Text(), nullable=True),
            sa.Column("encrypted_app_secret", sa.Text(), nullable=True),
            sa.Column("masked_app_secret", sa.String(length=64), nullable=True),
            sa.Column("app_secret_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("assigned_users_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["bm_id"], ["fb_bm_connections.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("bm_id", "fb_app_id", name="uq_fb_bm_app"),
        )
        op.create_index("ix_fb_bm_apps_bm_id", "fb_bm_apps", ["bm_id"], unique=False)
        op.create_index("ix_fb_bm_apps_fb_app_id", "fb_bm_apps", ["fb_app_id"], unique=False)

    if "fb_bm_system_users" not in existing_tables:
        op.create_table(
            "fb_bm_system_users",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("bm_id", sa.Integer(), nullable=False),
            sa.Column("fb_system_user_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False, server_default="EMPLOYEE"),
            sa.Column("meta_created_time", sa.String(length=64), nullable=True),
            sa.Column("assigned_page_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("assigned_app_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["bm_id"], ["fb_bm_connections.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("bm_id", "fb_system_user_id", name="uq_fb_bm_system_user"),
        )
        op.create_index("ix_fb_bm_system_users_bm_id", "fb_bm_system_users", ["bm_id"], unique=False)
        op.create_index(
            "ix_fb_bm_system_users_fb_system_user_id",
            "fb_bm_system_users",
            ["fb_system_user_id"],
            unique=False,
        )

    if "fb_bm_pages" not in existing_tables:
        op.create_table(
            "fb_bm_pages",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("bm_id", sa.Integer(), nullable=False),
            sa.Column("fb_page_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("category", sa.String(length=255), nullable=True),
            sa.Column("avatar_url", sa.Text(), nullable=True),
            sa.Column("followers_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fan_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("ownership_type", sa.String(length=32), nullable=False, server_default="owned"),
            sa.Column("assigned_users_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("is_excluded", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("excluded_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("excluded_reason", sa.Text(), nullable=True),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["bm_id"], ["fb_bm_connections.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("bm_id", "fb_page_id", name="uq_fb_bm_page"),
        )
        op.create_index("ix_fb_bm_pages_bm_id", "fb_bm_pages", ["bm_id"], unique=False)
        op.create_index("ix_fb_bm_pages_fb_page_id", "fb_bm_pages", ["fb_page_id"], unique=False)
        op.create_index("ix_fb_bm_pages_is_excluded", "fb_bm_pages", ["is_excluded"], unique=False)


def downgrade() -> None:
    op.drop_table("fb_bm_pages")
    op.drop_table("fb_bm_system_users")
    op.drop_table("fb_bm_apps")
    op.drop_table("fb_bm_connections")
