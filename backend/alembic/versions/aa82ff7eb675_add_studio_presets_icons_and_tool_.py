"""add studio presets icons and tool settings

Revision ID: aa82ff7eb675
Revises: 38cf9aaeece4
Create Date: 2026-11-28 05:48:47.963533

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'aa82ff7eb675'
down_revision: Union[str, Sequence[str], None] = '38cf9aaeece4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_icon_assets' not in existing_tables:
        op.create_table(
            'studio_icon_assets',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=160), nullable=False),
            sa.Column('file_path', sa.Text(), nullable=False),
            sa.Column('width', sa.Integer(), nullable=False),
            sa.Column('height', sa.Integer(), nullable=False),
            sa.Column('has_removed_bg', sa.Boolean(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'studio_presets' not in existing_tables:
        op.create_table(
            'studio_presets',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=160), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('filter_id', sa.Integer(), nullable=True),
            sa.Column('filter_intensity', sa.Float(), nullable=False),
            sa.Column('zoom_percent', sa.Float(), nullable=False),
            sa.Column('offset_y_percent', sa.Float(), nullable=False),
            sa.Column('background_mode', sa.String(length=16), nullable=False),
            sa.Column('speed', sa.Float(), nullable=False),
            sa.Column('enhance_mode', sa.String(length=24), nullable=False),
            sa.Column('enhance_strength', sa.Float(), nullable=False),
            sa.Column('subtitle_enabled', sa.Boolean(), nullable=False),
            sa.Column('subtitle_model', sa.String(length=32), nullable=False),
            sa.Column('subtitle_config_json', sa.Text(), nullable=False),
            sa.Column('overlays_json', sa.Text(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['filter_id'], ['studio_color_filters.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_studio_presets_filter_id'), 'studio_presets', ['filter_id'], unique=False)

    if 'studio_settings' in existing_tables:
        existing_cols = {c['name'] for c in inspector.get_columns('studio_settings')}
        if 'realesrgan_bin_path' not in existing_cols:
            op.add_column('studio_settings', sa.Column('realesrgan_bin_path', sa.Text(), nullable=True))
        if 'whisper_model_default' not in existing_cols:
            op.add_column(
                'studio_settings',
                sa.Column('whisper_model_default', sa.String(length=32), nullable=False, server_default='small.en'),
            )
        if 'use_nvenc' not in existing_cols:
            op.add_column(
                'studio_settings',
                sa.Column('use_nvenc', sa.Boolean(), nullable=False, server_default=sa.true()),
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_settings' in existing_tables:
        existing_cols = {c['name'] for c in inspector.get_columns('studio_settings')}
        if 'use_nvenc' in existing_cols:
            op.drop_column('studio_settings', 'use_nvenc')
        if 'whisper_model_default' in existing_cols:
            op.drop_column('studio_settings', 'whisper_model_default')
        if 'realesrgan_bin_path' in existing_cols:
            op.drop_column('studio_settings', 'realesrgan_bin_path')
    if 'studio_presets' in existing_tables:
        op.drop_index(op.f('ix_studio_presets_filter_id'), table_name='studio_presets')
        op.drop_table('studio_presets')
    if 'studio_icon_assets' in existing_tables:
        op.drop_table('studio_icon_assets')
