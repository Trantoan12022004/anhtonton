"""add stories scraper and cms tables

Revision ID: 4933910616d4
Revises: 43739b5f7408
Create Date: 2026-11-28 04:12:09.494522

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '4933910616d4'
down_revision: Union[str, Sequence[str], None] = '43739b5f7408'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'story_cms_configs' not in existing_tables:
        op.create_table(
            'story_cms_configs',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('api_base_url', sa.String(length=500), nullable=False),
            sa.Column('website_domain', sa.String(length=255), nullable=True),
            sa.Column('encrypted_api_token', sa.Text(), nullable=True),
            sa.Column('masked_api_token', sa.String(length=64), nullable=True),
            sa.Column('encrypted_upload_token', sa.Text(), nullable=True),
            sa.Column('masked_upload_token', sa.String(length=64), nullable=True),
            sa.Column('default_author', sa.String(length=120), nullable=True),
            sa.Column('default_category_id', sa.Integer(), nullable=True),
            sa.Column('default_tag_ids_json', sa.Text(), nullable=False),
            sa.Column('story_output_dir', sa.Text(), nullable=False),
            sa.Column('ai_enabled', sa.Boolean(), nullable=False),
            sa.Column('agy_model', sa.String(length=100), nullable=True),
            sa.Column('auto_download_images', sa.Boolean(), nullable=False),
            sa.Column('auto_translate_en', sa.Boolean(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'story_site_profiles' not in existing_tables:
        op.create_table(
            'story_site_profiles',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('domain', sa.String(length=255), nullable=False),
            sa.Column('parser_type', sa.String(length=32), nullable=False),
            sa.Column('recipe_json', sa.Text(), nullable=False),
            sa.Column('learned_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_story_site_profiles_domain'), 'story_site_profiles', ['domain'], unique=True)

    if 'scraped_stories' not in existing_tables:
        op.create_table(
            'scraped_stories',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('site_profile_id', sa.Integer(), nullable=True),
            sa.Column('source_url', sa.Text(), nullable=False),
            sa.Column('source_domain', sa.String(length=255), nullable=False),
            sa.Column('parser_used', sa.String(length=64), nullable=False),
            sa.Column('detected_language', sa.String(length=16), nullable=False),
            sa.Column('was_translated', sa.Boolean(), nullable=False),
            sa.Column('title', sa.String(length=500), nullable=False),
            sa.Column('slug', sa.String(length=255), nullable=False),
            sa.Column('cover_image_url', sa.Text(), nullable=True),
            sa.Column('cover_local_path', sa.Text(), nullable=True),
            sa.Column('output_dir', sa.Text(), nullable=True),
            sa.Column('total_chapters', sa.Integer(), nullable=False),
            sa.Column('status', sa.String(length=32), nullable=False),
            sa.Column('progress_message', sa.Text(), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('ai_assisted', sa.Boolean(), nullable=False),
            sa.Column('cms_series_name', sa.String(length=500), nullable=True),
            sa.Column('cms_series_id', sa.Integer(), nullable=True),
            sa.Column('cms_series_slug', sa.String(length=255), nullable=True),
            sa.Column('first_chapter_url', sa.Text(), nullable=True),
            sa.Column('publication_json', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['site_profile_id'], ['story_site_profiles.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_scraped_stories_slug'), 'scraped_stories', ['slug'], unique=False)
        op.create_index(op.f('ix_scraped_stories_source_domain'), 'scraped_stories', ['source_domain'], unique=False)
        op.create_index(op.f('ix_scraped_stories_status'), 'scraped_stories', ['status'], unique=False)

    if 'story_chapters' not in existing_tables:
        op.create_table(
            'story_chapters',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('story_id', sa.Integer(), nullable=False),
            sa.Column('chapter_number', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=500), nullable=False),
            sa.Column('source_url', sa.Text(), nullable=True),
            sa.Column('content_elements_json', sa.Text(), nullable=False),
            sa.Column('featured_image_url', sa.Text(), nullable=True),
            sa.Column('content_hash', sa.String(length=64), nullable=False),
            sa.Column('word_count', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(['story_id'], ['scraped_stories.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_story_chapters_story_id'), 'story_chapters', ['story_id'], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if 'story_chapters' in existing_tables:
        op.drop_index(op.f('ix_story_chapters_story_id'), table_name='story_chapters')
        op.drop_table('story_chapters')
    if 'scraped_stories' in existing_tables:
        op.drop_index(op.f('ix_scraped_stories_status'), table_name='scraped_stories')
        op.drop_index(op.f('ix_scraped_stories_source_domain'), table_name='scraped_stories')
        op.drop_index(op.f('ix_scraped_stories_slug'), table_name='scraped_stories')
        op.drop_table('scraped_stories')
    if 'story_site_profiles' in existing_tables:
        op.drop_index(op.f('ix_story_site_profiles_domain'), table_name='story_site_profiles')
        op.drop_table('story_site_profiles')
    if 'story_cms_configs' in existing_tables:
        op.drop_table('story_cms_configs')
