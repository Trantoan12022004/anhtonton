from datetime import datetime
from pydantic import BaseModel, Field


class DriveCandidateOut(BaseModel):
    drive_root: str
    suggested_sync_dir: str
    already_has_data: bool = False


class SyncCountsOut(BaseModel):
    tokens: int = 0
    pages: int = 0
    content_items: int = 0
    presets: int = 0
    stories: int = 0
    site_issues: int = 0
    campaigns: int = 0


class SyncManifestOut(BaseModel):
    revision: int = 0
    updated_at: str | None = None
    device_name: str | None = None
    counts: SyncCountsOut = Field(default_factory=SyncCountsOut)


class SyncStatusOut(BaseModel):
    configured: bool
    sync_dir: str | None = None
    sync_dir_exists: bool = False
    media_dir: str
    device_name: str
    auto_sync_enabled: bool
    local_revision: int = 0
    drive_revision: int = 0
    state: str  # "not_configured" | "dir_missing" | "in_sync" | "drive_newer" | "local_only" | "empty_drive"
    last_synced_at: datetime | None = None
    last_sync_direction: str | None = None
    last_error: str | None = None
    drive_manifest: SyncManifestOut | None = None
    local_counts: SyncCountsOut = Field(default_factory=SyncCountsOut)
    has_backup: bool = False
    latest_backup_name: str | None = None


class SyncConfigUpdate(BaseModel):
    sync_dir: str | None = None
    clear_sync_dir: bool = False
    device_name: str | None = None
    auto_sync_enabled: bool | None = None
    auto_load_if_exists: bool = True


class SyncActionResultOut(BaseModel):
    action: str  # "saved" | "loaded" | "noop" | "restored"
    message: str
    revision: int = 0
    copied_external_files: int = 0
    backup_path: str | None = None
    status: SyncStatusOut
