"""add AI video (TTD Ripper + Dopie Muse 2) columns to studio settings and auto pipeline tables

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-12-28 18:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d9e0f1a2b3"
down_revision: Union[str, Sequence[str], None] = "b7c8d9e0f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table: str) -> set[str]:
    if table not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "studio_settings" in tables:
        cols = _col_names(inspector, "studio_settings")
        add_cols = [
            ("dopie_api_key", sa.Column("dopie_api_key", sa.Text(), nullable=True)),
            (
                "dopie_base_url",
                sa.Column(
                    "dopie_base_url",
                    sa.String(length=255),
                    nullable=False,
                    server_default="https://dopie.ai.vn/api",
                ),
            ),
            (
                "dopie_default_model",
                sa.Column(
                    "dopie_default_model",
                    sa.String(length=64),
                    nullable=False,
                    server_default="muse-2",
                ),
            ),
            (
                "dopie_default_server_id",
                sa.Column(
                    "dopie_default_server_id",
                    sa.String(length=32),
                    nullable=False,
                    server_default="auto",
                ),
            ),
            (
                "dopie_default_resolution",
                sa.Column(
                    "dopie_default_resolution",
                    sa.String(length=32),
                    nullable=False,
                    server_default="720p",
                ),
            ),
            (
                "dopie_default_aspect_ratio",
                sa.Column(
                    "dopie_default_aspect_ratio",
                    sa.String(length=16),
                    nullable=False,
                    server_default="9:16",
                ),
            ),
            (
                "dopie_default_duration",
                sa.Column(
                    "dopie_default_duration",
                    sa.Integer(),
                    nullable=False,
                    server_default="10",
                ),
            ),
            (
                "dopie_default_videos_per_prompt",
                sa.Column(
                    "dopie_default_videos_per_prompt",
                    sa.Integer(),
                    nullable=False,
                    server_default="1",
                ),
            ),
            (
                "ttd_ripper_url",
                sa.Column(
                    "ttd_ripper_url",
                    sa.String(length=255),
                    nullable=False,
                    server_default="https://ttdtools.site/ripper",
                ),
            ),
        ]
        for col_name, col_def in add_cols:
            if col_name not in cols:
                op.add_column("studio_settings", col_def)

    if "studio_auto_jobs" in tables:
        cols = _col_names(inspector, "studio_auto_jobs")
        if "ai_video_enabled" not in cols:
            op.add_column(
                "studio_auto_jobs",
                sa.Column(
                    "ai_video_enabled",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )
        if "ai_pause_before_generate" not in cols:
            op.add_column(
                "studio_auto_jobs",
                sa.Column(
                    "ai_pause_before_generate",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )
        if "ai_video_config_json" not in cols:
            op.add_column(
                "studio_auto_jobs",
                sa.Column("ai_video_config_json", sa.Text(), nullable=True),
            )

    if "studio_auto_items" in tables:
        cols = _col_names(inspector, "studio_auto_items")
        if "ai_prompt" not in cols:
            op.add_column("studio_auto_items", sa.Column("ai_prompt", sa.Text(), nullable=True))
        if "ai_prompt_source" not in cols:
            op.add_column(
                "studio_auto_items",
                sa.Column("ai_prompt_source", sa.String(length=32), nullable=True),
            )
        if "ai_generations_json" not in cols:
            op.add_column(
                "studio_auto_items",
                sa.Column(
                    "ai_generations_json",
                    sa.Text(),
                    nullable=False,
                    server_default="[]",
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "studio_auto_items" in tables:
        cols = _col_names(inspector, "studio_auto_items")
        for col_name in ("ai_generations_json", "ai_prompt_source", "ai_prompt"):
            if col_name in cols:
                op.drop_column("studio_auto_items", col_name)

    if "studio_auto_jobs" in tables:
        cols = _col_names(inspector, "studio_auto_jobs")
        for col_name in ("ai_video_config_json", "ai_pause_before_generate", "ai_video_enabled"):
            if col_name in cols:
                op.drop_column("studio_auto_jobs", col_name)

    if "studio_settings" in tables:
        cols = _col_names(inspector, "studio_settings")
        for col_name in (
            "ttd_ripper_url",
            "dopie_default_videos_per_prompt",
            "dopie_default_duration",
            "dopie_default_aspect_ratio",
            "dopie_default_resolution",
            "dopie_default_server_id",
            "dopie_default_model",
            "dopie_base_url",
            "dopie_api_key",
        ):
            if col_name in cols:
                op.drop_column("studio_settings", col_name)
