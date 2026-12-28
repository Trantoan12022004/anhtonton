from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StudioSettings(Base):
    __tablename__ = "studio_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    capcut_cache_dir: Mapped[str | None] = mapped_column(Text, nullable=True)
    realesrgan_bin_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    whisper_model_default: Mapped[str] = mapped_column(String(32), default="small.en", nullable=False)
    use_nvenc: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_concurrent_video_jobs: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    custom_media_dir: Mapped[str | None] = mapped_column(Text, nullable=True)

    # AI Video Automation (TTD Ripper -> Dopie AI Muse 2)
    dopie_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    dopie_base_url: Mapped[str] = mapped_column(
        String(255), default="https://dopie.ai.vn/api", nullable=False
    )
    dopie_default_model: Mapped[str] = mapped_column(String(64), default="muse-2", nullable=False)
    dopie_default_server_id: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    dopie_default_resolution: Mapped[str] = mapped_column(
        String(32), default="720p", nullable=False
    )
    dopie_default_aspect_ratio: Mapped[str] = mapped_column(
        String(16), default="9:16", nullable=False
    )
    dopie_default_duration: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    dopie_default_videos_per_prompt: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    ttd_ripper_url: Mapped[str] = mapped_column(
        String(255), default="https://ttdtools.site/ripper", nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioColorFilter(Base):
    __tablename__ = "studio_color_filters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    # "capcut_cache" | "custom" | "builtin"
    source_type: Mapped[str] = mapped_column(String(32), default="capcut_cache", nullable=False, index=True)
    capcut_effect_id: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True, index=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_vip_tag: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    lut_cube_path: Mapped[str] = mapped_column(Text, nullable=False)
    cover_local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    lut_size: Mapped[int] = mapped_column(Integer, default=33, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioIconAsset(Base):
    __tablename__ = "studio_icon_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    has_removed_bg: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StudioOutroAsset(Base):
    __tablename__ = "studio_outro_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StudioPreset(Base):
    __tablename__ = "studio_presets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    filter_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("studio_color_filters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filter_intensity: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)

    outro_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("studio_outro_assets.id", ondelete="SET NULL"), nullable=True, index=True
    )

    zoom_percent: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    offset_x_percent: Mapped[float] = mapped_column(Float, default=0.0, server_default="0.0", nullable=False)
    offset_y_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # "blur" | "black"
    background_mode: Mapped[str] = mapped_column(String(16), default="blur", nullable=False)
    speed: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    # "none" | "hd_fast" | "ai_realesrgan"
    enhance_mode: Mapped[str] = mapped_column(String(24), default="none", nullable=False)
    enhance_strength: Mapped[float] = mapped_column(Float, default=55.0, nullable=False)

    subtitle_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    subtitle_model: Mapped[str] = mapped_column(String(32), default="small.en", nullable=False)
    subtitle_config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)

    overlays_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    export_config_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", nullable=False)
    preview_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioBatchJob(Base):
    """Option 1 batch job: N source videos x M presets -> N*M rendered videos saved to Content."""

    __tablename__ = "studio_batch_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    # queued | running | completed | partial | failed
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False, index=True)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_dir: Mapped[str] = mapped_column(Text, nullable=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioBatchItem(Base):
    """Individual (video x preset) render item belonging to a StudioBatchJob."""

    __tablename__ = "studio_batch_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("studio_batch_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_video_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_video_name: Mapped[str] = mapped_column(String(255), nullable=False)
    preset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preset_name: Mapped[str] = mapped_column(String(160), nullable=False)
    # pending | running | completed | failed
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    progress_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    progress_message: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    output_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    encoder_used: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioAutoJob(Base):
    """Option 2 full auto pipeline job: Reels URLs -> Caption -> Story Scrape -> M Presets -> Content."""

    __tablename__ = "studio_auto_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    # queued | running | pausing | paused | waiting_input | completed | partial | failed | cancelled
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False, index=True)
    preset_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    pause_before_scrape: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    append_link_to_caption: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    translate_to_en: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    max_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("content_projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ai_video_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ai_pause_before_generate: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ai_video_config_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    waiting_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    output_dir: Mapped[str] = mapped_column(Text, nullable=False)
    excel_export_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class StudioAutoItem(Base):
    """Per-Reels item tracked through Download -> Story Link -> Scrape -> M Presets -> Content."""

    __tablename__ = "studio_auto_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("studio_auto_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    index_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reels_url: Mapped[str] = mapped_column(Text, nullable=False)
    # pending | paused | downloading | download_failed | waiting_story_url | scraping_story | waiting_chapter_url | rendering | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    # download | scrape | render | done
    checkpoint_stage: Mapped[str] = mapped_column(String(24), default="download", nullable=False)
    content_source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    progress_message: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    downloaded_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    reels_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    reels_caption: Mapped[str | None] = mapped_column(Text, nullable=True)

    extracted_story_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    story_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    scraped_story_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    story_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_chapter_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_chapters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    final_caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    rendered_outputs_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    # AI Video (TTD Ripper -> Dopie Muse 2) per-item checkpoint fields
    ai_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_prompt_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_generations_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
