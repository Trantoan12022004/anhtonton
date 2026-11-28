"""add download item caption and studio auto pipeline tables

Revision ID: 4f9e1a63c2d8
Revises: 8b7c3e91f402
Create Date: 2026-11-28 12:48:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '4f9e1a63c2d8'
down_revision: Union[str, Sequence[str], None] = '8b7c3e91f402'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'media_download_items' in existing_tables:
        cols = {c['name'] for c in inspector.get_columns('media_download_items')}
        if 'caption' not in cols:
            op.add_column('media_download_items', sa.Column('caption', sa.Text(), nullable=True))

    if 'studio_auto_jobs' not in existing_tables:
        op.create_table(
            'studio_auto_jobs',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('batch_slug', sa.String(length=64), nullable=False),
            sa.Column('status', sa.String(length=24), nullable=False, server_default='queued'),
            sa.Column('preset_ids_json', sa.Text(), nullable=False, server_default='[]'),
            sa.Column('pause_before_scrape', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('total_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('completed_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('waiting_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('failed_items', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('output_dir', sa.Text(), nullable=False),
            sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('batch_slug'),
        )
        op.create_index('ix_studio_auto_jobs_batch_slug', 'studio_auto_jobs', ['batch_slug'], unique=True)
        op.create_index('ix_studio_auto_jobs_status', 'studio_auto_jobs', ['status'], unique=False)
        op.create_index('ix_studio_auto_jobs_created_at', 'studio_auto_jobs', ['created_at'], unique=False)

    if 'studio_auto_items' not in existing_tables:
        op.create_table(
            'studio_auto_items',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('job_id', sa.Integer(), nullable=False),
            sa.Column('index_number', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('reels_url', sa.Text(), nullable=False),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='pending'),
            sa.Column('progress_percent', sa.Float(), nullable=False, server_default='0'),
            sa.Column('progress_message', sa.String(length=255), nullable=False, server_default=''),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('downloaded_video_path', sa.Text(), nullable=True),
            sa.Column('reels_title', sa.Text(), nullable=True),
            sa.Column('reels_caption', sa.Text(), nullable=True),
            sa.Column('extracted_story_url', sa.Text(), nullable=True),
            sa.Column('story_url', sa.Text(), nullable=True),
            sa.Column('scraped_story_id', sa.Integer(), nullable=True),
            sa.Column('story_title', sa.String(length=255), nullable=True),
            sa.Column('first_chapter_url', sa.Text(), nullable=True),
            sa.Column('total_chapters', sa.Integer(), nullable=True),
            sa.Column('cover_image_url', sa.Text(), nullable=True),
            sa.Column('final_caption', sa.Text(), nullable=True),
            sa.Column('rendered_outputs_json', sa.Text(), nullable=False, server_default='[]'),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['job_id'], ['studio_auto_jobs.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_studio_auto_items_job_id', 'studio_auto_items', ['job_id'], unique=False)
        op.create_index('ix_studio_auto_items_status', 'studio_auto_items', ['status'], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if 'studio_auto_items' in existing_tables:
        op.drop_table('studio_auto_items')
    if 'studio_auto_jobs' in existing_tables:
        op.drop_table('studio_auto_jobs')
    if 'media_download_items' in existing_tables:
        cols = {c['name'] for c in inspector.get_columns('media_download_items')}
        if 'caption' in cols:
            op.drop_column('media_download_items', 'caption')
