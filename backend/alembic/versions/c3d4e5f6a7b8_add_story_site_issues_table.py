"""add story_site_issues table for tracking failed and missing-chapter story sites

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-03 23:25:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if "story_site_issues" not in existing_tables:
        op.create_table(
            "story_site_issues",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("domain", sa.String(length=255), nullable=False),
            sa.Column("sample_url", sa.Text(), nullable=False),
            sa.Column("issue_type", sa.String(length=32), nullable=False),
            sa.Column("source_mode", sa.String(length=16), nullable=False, server_default="manual"),
            sa.Column("story_id", sa.Integer(), nullable=True),
            sa.Column("auto_item_id", sa.Integer(), nullable=True),
            sa.Column("story_title", sa.String(length=500), nullable=True),
            sa.Column("parser_used", sa.String(length=64), nullable=True),
            sa.Column("scraped_chapters", sa.Integer(), nullable=True),
            sa.Column("expected_chapters", sa.Integer(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("user_note", sa.Text(), nullable=True),
            sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("is_fixed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("fixed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("fix_note", sa.Text(), nullable=True),
            sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["story_id"], ["scraped_stories.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_story_site_issues_domain"), "story_site_issues", ["domain"], unique=False)
        op.create_index(op.f("ix_story_site_issues_issue_type"), "story_site_issues", ["issue_type"], unique=False)
        op.create_index(op.f("ix_story_site_issues_source_mode"), "story_site_issues", ["source_mode"], unique=False)
        op.create_index(op.f("ix_story_site_issues_story_id"), "story_site_issues", ["story_id"], unique=False)
        op.create_index(op.f("ix_story_site_issues_auto_item_id"), "story_site_issues", ["auto_item_id"], unique=False)
        op.create_index(op.f("ix_story_site_issues_is_fixed"), "story_site_issues", ["is_fixed"], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if "story_site_issues" in existing_tables:
        op.drop_index(op.f("ix_story_site_issues_is_fixed"), table_name="story_site_issues")
        op.drop_index(op.f("ix_story_site_issues_auto_item_id"), table_name="story_site_issues")
        op.drop_index(op.f("ix_story_site_issues_story_id"), table_name="story_site_issues")
        op.drop_index(op.f("ix_story_site_issues_source_mode"), table_name="story_site_issues")
        op.drop_index(op.f("ix_story_site_issues_issue_type"), table_name="story_site_issues")
        op.drop_index(op.f("ix_story_site_issues_domain"), table_name="story_site_issues")
        op.drop_table("story_site_issues")
