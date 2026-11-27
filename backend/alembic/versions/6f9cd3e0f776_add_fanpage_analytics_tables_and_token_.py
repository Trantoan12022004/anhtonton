"""add fanpage analytics tables and token lock source

Revision ID: 6f9cd3e0f776
Revises: 97525cd7a289
Create Date: 2026-11-28 01:54:57.227276

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '6f9cd3e0f776'
down_revision: Union[str, Sequence[str], None] = '97525cd7a289'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if 'analytics_settings' not in existing_tables:
        op.create_table(
            'analytics_settings',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('auto_sync_enabled', sa.Boolean(), nullable=False),
            sa.Column('sync_interval_minutes', sa.Integer(), nullable=False),
            sa.Column('reels_limit_per_page', sa.Integer(), nullable=False),
            sa.Column('last_auto_sync_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'analytics_sync_jobs' not in existing_tables:
        op.create_table(
            'analytics_sync_jobs',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('trigger_type', sa.String(length=20), nullable=False),
            sa.Column('scope_label', sa.String(length=200), nullable=False),
            sa.Column('status', sa.String(length=24), nullable=False),
            sa.Column('total_pages', sa.Integer(), nullable=False),
            sa.Column('processed_pages', sa.Integer(), nullable=False),
            sa.Column('succeeded_pages', sa.Integer(), nullable=False),
            sa.Column('failed_pages', sa.Integer(), nullable=False),
            sa.Column('skipped_pages', sa.Integer(), nullable=False),
            sa.Column('current_page_name', sa.String(length=255), nullable=True),
            sa.Column('error_summary', sa.Text(), nullable=True),
            sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'fb_page_groups' not in existing_tables:
        op.create_table(
            'fb_page_groups',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('name', sa.String(length=100), nullable=False),
            sa.Column('description', sa.String(length=500), nullable=True),
            sa.Column('color', sa.String(length=32), nullable=False),
            sa.Column('sort_order', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('name'),
        )

    if 'fb_page_snapshots' not in existing_tables:
        op.create_table(
            'fb_page_snapshots',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('page_id', sa.Integer(), nullable=False),
            sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('followers_count', sa.Integer(), nullable=False),
            sa.Column('fan_count', sa.Integer(), nullable=False),
            sa.Column('reels_count', sa.Integer(), nullable=False),
            sa.Column('total_reel_views', sa.BigInteger(), nullable=False),
            sa.Column('total_reel_engagements', sa.BigInteger(), nullable=False),
            sa.ForeignKeyConstraint(['page_id'], ['fb_pages.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_fb_page_snapshots_captured_at'), 'fb_page_snapshots', ['captured_at'], unique=False)
        op.create_index(op.f('ix_fb_page_snapshots_page_id'), 'fb_page_snapshots', ['page_id'], unique=False)

    if 'fb_page_states' not in existing_tables:
        op.create_table(
            'fb_page_states',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('page_id', sa.Integer(), nullable=False),
            sa.Column('page_group_id', sa.Integer(), nullable=True),
            sa.Column('lock_type', sa.String(length=32), nullable=False),
            sa.Column('locked_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
            sa.Column('lock_reason', sa.Text(), nullable=True),
            sa.Column('reels_count', sa.Integer(), nullable=False),
            sa.Column('total_reel_views', sa.BigInteger(), nullable=False),
            sa.Column('total_reel_engagements', sa.BigInteger(), nullable=False),
            sa.Column('views_delta_24h', sa.BigInteger(), nullable=False),
            sa.Column('viral_reels_count', sa.Integer(), nullable=False),
            sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('last_error', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['page_group_id'], ['fb_page_groups.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['page_id'], ['fb_pages.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_fb_page_states_page_group_id'), 'fb_page_states', ['page_group_id'], unique=False)
        op.create_index(op.f('ix_fb_page_states_page_id'), 'fb_page_states', ['page_id'], unique=True)

    if 'fb_reels' not in existing_tables:
        op.create_table(
            'fb_reels',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('page_id', sa.Integer(), nullable=False),
            sa.Column('fb_reel_id', sa.String(length=80), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('permalink_url', sa.Text(), nullable=True),
            sa.Column('thumbnail_url', sa.Text(), nullable=True),
            sa.Column('length_seconds', sa.Float(), nullable=True),
            sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('views', sa.BigInteger(), nullable=False),
            sa.Column('plays', sa.BigInteger(), nullable=False),
            sa.Column('replays', sa.BigInteger(), nullable=False),
            sa.Column('reach', sa.BigInteger(), nullable=False),
            sa.Column('likes', sa.Integer(), nullable=False),
            sa.Column('comments', sa.Integer(), nullable=False),
            sa.Column('shares', sa.Integer(), nullable=False),
            sa.Column('avg_watch_time_ms', sa.Integer(), nullable=False),
            sa.Column('engagement_rate', sa.Float(), nullable=False),
            sa.Column('views_delta_last', sa.BigInteger(), nullable=False),
            sa.Column('views_delta_24h', sa.BigInteger(), nullable=False),
            sa.Column('is_viral', sa.Boolean(), nullable=False),
            sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['page_id'], ['fb_pages.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_fb_reels_fb_reel_id'), 'fb_reels', ['fb_reel_id'], unique=True)
        op.create_index(op.f('ix_fb_reels_is_viral'), 'fb_reels', ['is_viral'], unique=False)
        op.create_index(op.f('ix_fb_reels_page_id'), 'fb_reels', ['page_id'], unique=False)
        op.create_index(op.f('ix_fb_reels_published_at'), 'fb_reels', ['published_at'], unique=False)

    if 'fb_reel_snapshots' not in existing_tables:
        op.create_table(
            'fb_reel_snapshots',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('reel_id', sa.Integer(), nullable=False),
            sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('views', sa.BigInteger(), nullable=False),
            sa.Column('plays', sa.BigInteger(), nullable=False),
            sa.Column('reach', sa.BigInteger(), nullable=False),
            sa.Column('likes', sa.Integer(), nullable=False),
            sa.Column('comments', sa.Integer(), nullable=False),
            sa.Column('shares', sa.Integer(), nullable=False),
            sa.Column('avg_watch_time_ms', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['reel_id'], ['fb_reels.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_fb_reel_snapshots_captured_at'), 'fb_reel_snapshots', ['captured_at'], unique=False)
        op.create_index(op.f('ix_fb_reel_snapshots_reel_id'), 'fb_reel_snapshots', ['reel_id'], unique=False)

    fb_token_cols = {c['name'] for c in inspector.get_columns('fb_tokens')}
    if 'lock_source' not in fb_token_cols:
        op.add_column('fb_tokens', sa.Column('lock_source', sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column('fb_tokens', 'lock_source')
    op.drop_index(op.f('ix_fb_reel_snapshots_reel_id'), table_name='fb_reel_snapshots')
    op.drop_index(op.f('ix_fb_reel_snapshots_captured_at'), table_name='fb_reel_snapshots')
    op.drop_table('fb_reel_snapshots')
    op.drop_index(op.f('ix_fb_reels_published_at'), table_name='fb_reels')
    op.drop_index(op.f('ix_fb_reels_page_id'), table_name='fb_reels')
    op.drop_index(op.f('ix_fb_reels_is_viral'), table_name='fb_reels')
    op.drop_index(op.f('ix_fb_reels_fb_reel_id'), table_name='fb_reels')
    op.drop_table('fb_reels')
    op.drop_index(op.f('ix_fb_page_states_page_id'), table_name='fb_page_states')
    op.drop_index(op.f('ix_fb_page_states_page_group_id'), table_name='fb_page_states')
    op.drop_table('fb_page_states')
    op.drop_index(op.f('ix_fb_page_snapshots_page_id'), table_name='fb_page_snapshots')
    op.drop_index(op.f('ix_fb_page_snapshots_captured_at'), table_name='fb_page_snapshots')
    op.drop_table('fb_page_snapshots')
    op.drop_table('fb_page_groups')
    op.drop_table('analytics_sync_jobs')
    op.drop_table('analytics_settings')
