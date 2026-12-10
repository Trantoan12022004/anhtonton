"""add content projects, sort_order, story max_chapters, and studio auto checkpoints

Revision ID: r7b8c9d0e1f2
Revises: q6a7b8c9d0e1
Create Date: 2026-12-10 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "r7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "q6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def _index_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table) if idx.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # 1. content_projects table
    if "content_projects" not in tables:
        op.create_table(
            "content_projects",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("color", sa.String(length=24), nullable=False, server_default="#6366F1"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_content_projects_name", "content_projects", ["name"])
        op.create_index("ix_content_projects_status", "content_projects", ["status"])
        op.create_index("ix_content_projects_created_at", "content_projects", ["created_at"])

    # 2. content_sources: project_id, sort_order
    if "content_sources" in tables:
        cols = _col_names(inspector, "content_sources")
        idxs = _index_names(inspector, "content_sources")
        if "project_id" not in cols:
            op.add_column("content_sources", sa.Column("project_id", sa.Integer(), nullable=True))
        if "ix_content_sources_project_id" not in idxs:
            op.create_index("ix_content_sources_project_id", "content_sources", ["project_id"])
        if "sort_order" not in cols:
            op.add_column(
                "content_sources",
                sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            )
            # Backfill sequential sort_order from oldest to newest
            rows = bind.execute(
                sa.text("SELECT id FROM content_sources ORDER BY created_at ASC, id ASC")
            ).fetchall()
            for idx_num, (row_id,) in enumerate(rows, start=1):
                bind.execute(
                    sa.text("UPDATE content_sources SET sort_order = :ord WHERE id = :rid"),
                    {"ord": idx_num, "rid": row_id},
                )
        if "ix_content_sources_sort_order" not in idxs:
            op.create_index("ix_content_sources_sort_order", "content_sources", ["sort_order"])

    # 3. content_items: project_id, sort_order
    if "content_items" in tables:
        cols = _col_names(inspector, "content_items")
        idxs = _index_names(inspector, "content_items")
        if "project_id" not in cols:
            op.add_column("content_items", sa.Column("project_id", sa.Integer(), nullable=True))
        if "ix_content_items_project_id" not in idxs:
            op.create_index("ix_content_items_project_id", "content_items", ["project_id"])
        if "sort_order" not in cols:
            op.add_column(
                "content_items",
                sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            )
            rows = bind.execute(
                sa.text("SELECT id FROM content_items ORDER BY created_at ASC, id ASC")
            ).fetchall()
            for idx_num, (row_id,) in enumerate(rows, start=1):
                bind.execute(
                    sa.text("UPDATE content_items SET sort_order = :ord WHERE id = :rid"),
                    {"ord": idx_num, "rid": row_id},
                )
        if "ix_content_items_sort_order" not in idxs:
            op.create_index("ix_content_items_sort_order", "content_items", ["sort_order"])

    # 4. story_cms_configs: default_max_chapters
    if "story_cms_configs" in tables:
        cols = _col_names(inspector, "story_cms_configs")
        if "default_max_chapters" not in cols:
            op.add_column(
                "story_cms_configs",
                sa.Column("default_max_chapters", sa.Integer(), nullable=True),
            )

    # 5. studio_batch_jobs: project_id
    if "studio_batch_jobs" in tables:
        cols = _col_names(inspector, "studio_batch_jobs")
        idxs = _index_names(inspector, "studio_batch_jobs")
        if "project_id" not in cols:
            op.add_column("studio_batch_jobs", sa.Column("project_id", sa.Integer(), nullable=True))
        if "ix_studio_batch_jobs_project_id" not in idxs:
            op.create_index("ix_studio_batch_jobs_project_id", "studio_batch_jobs", ["project_id"])

    # 6. studio_auto_jobs: max_chapters, project_id, excel_export_path, paused_at
    if "studio_auto_jobs" in tables:
        cols = _col_names(inspector, "studio_auto_jobs")
        idxs = _index_names(inspector, "studio_auto_jobs")
        if "max_chapters" not in cols:
            op.add_column(
                "studio_auto_jobs", sa.Column("max_chapters", sa.Integer(), nullable=True)
            )
        if "project_id" not in cols:
            op.add_column("studio_auto_jobs", sa.Column("project_id", sa.Integer(), nullable=True))
        if "ix_studio_auto_jobs_project_id" not in idxs:
            op.create_index("ix_studio_auto_jobs_project_id", "studio_auto_jobs", ["project_id"])
        if "excel_export_path" not in cols:
            op.add_column(
                "studio_auto_jobs", sa.Column("excel_export_path", sa.Text(), nullable=True)
            )
        if "paused_at" not in cols:
            op.add_column(
                "studio_auto_jobs",
                sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
            )

    # 7. studio_auto_items: checkpoint_stage, content_source_id
    if "studio_auto_items" in tables:
        cols = _col_names(inspector, "studio_auto_items")
        if "checkpoint_stage" not in cols:
            op.add_column(
                "studio_auto_items",
                sa.Column(
                    "checkpoint_stage",
                    sa.String(length=24),
                    nullable=False,
                    server_default="download",
                ),
            )
            # Backfill checkpoint_stage for existing rows
            bind.execute(
                sa.text(
                    "UPDATE studio_auto_items SET checkpoint_stage = 'done' WHERE status = 'completed'"
                )
            )
            bind.execute(
                sa.text(
                    "UPDATE studio_auto_items SET checkpoint_stage = 'render' "
                    "WHERE status != 'completed' AND first_chapter_url IS NOT NULL AND first_chapter_url != ''"
                )
            )
            bind.execute(
                sa.text(
                    "UPDATE studio_auto_items SET checkpoint_stage = 'scrape' "
                    "WHERE status != 'completed' AND checkpoint_stage = 'download' "
                    "AND downloaded_video_path IS NOT NULL AND downloaded_video_path != ''"
                )
            )
        if "content_source_id" not in cols:
            op.add_column(
                "studio_auto_items", sa.Column("content_source_id", sa.Integer(), nullable=True)
            )


def downgrade() -> None:
    pass
