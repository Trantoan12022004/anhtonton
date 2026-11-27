from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


FilterSourceLiteral = Literal["capcut_cache", "custom", "builtin"]


class StudioSettingsOut(BaseModel):
    capcut_cache_dir: str
    capcut_cache_exists: bool
    updated_at: datetime


class StudioSettingsUpdate(BaseModel):
    capcut_cache_dir: str | None = None


class ColorFilterOut(BaseModel):
    id: int
    name: str
    slug: str
    source_type: str
    capcut_effect_id: str | None = None
    category: str | None = None
    is_vip_tag: bool = False
    lut_cube_path: str
    lut_size: int
    cover_url: str | None = None
    created_at: datetime
    updated_at: datetime


class CapcutScanResultOut(BaseModel):
    capcut_cache_dir: str
    scanned_effect_dirs: int
    matched_capcut_filters: int
    imported_new: int
    updated_existing: int
    skipped_non_lut: int
    message: str
    filters: list[ColorFilterOut] = Field(default_factory=list)


class FilterPreviewRequest(BaseModel):
    video_path: str | None = None
    intensity: float = Field(default=100.0, ge=0.0, le=100.0)
