"""add studio settings and color filters tables

Revision ID: 38cf9aaeece4
Revises: 4933910616d4
Create Date: 2026-11-28 05:35:24.608876

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '38cf9aaeece4'
down_revision: Union[str, Sequence[str], None] = '4933910616d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_color_filters' not in existing_tables:
        op.create_table(
            'studio_color_filters',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=160), nullable=False),
            sa.Column('slug', sa.String(length=180), nullable=False),
            sa.Column('source_type', sa.String(length=32), nullable=False),
            sa.Column('capcut_effect_id', sa.String(length=80), nullable=True),
            sa.Column('category', sa.String(length=100), nullable=True),
            sa.Column('is_vip_tag', sa.Boolean(), nullable=False),
            sa.Column('lut_cube_path', sa.Text(), nullable=False),
            sa.Column('cover_local_path', sa.Text(), nullable=True),
            sa.Column('lut_size', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_studio_color_filters_capcut_effect_id'), 'studio_color_filters', ['capcut_effect_id'], unique=True)
        op.create_index(op.f('ix_studio_color_filters_slug'), 'studio_color_filters', ['slug'], unique=True)
        op.create_index(op.f('ix_studio_color_filters_source_type'), 'studio_color_filters', ['source_type'], unique=False)

    if 'studio_settings' not in existing_tables:
        op.create_table(
            'studio_settings',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('capcut_cache_dir', sa.Text(), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'studio_settings' in existing_tables:
        op.drop_table('studio_settings')
    if 'studio_color_filters' in existing_tables:
        op.drop_index(op.f('ix_studio_color_filters_source_type'), table_name='studio_color_filters')
        op.drop_index(op.f('ix_studio_color_filters_slug'), table_name='studio_color_filters')
        op.drop_index(op.f('ix_studio_color_filters_capcut_effect_id'), table_name='studio_color_filters')
        op.drop_table('studio_color_filters')
