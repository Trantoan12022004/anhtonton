from functools import lru_cache
from pathlib import Path
import sys
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = (
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])).resolve()
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2]
)

# Cấu hình Google Apps Script Web App cho tab Báo lỗi (chỉ cấu hình trong code / .env, không hiển thị ra UI).
DEFAULT_ISSUE_TRACKER_SHEET_URL: str | None = "https://script.google.com/macros/s/AKfycbyh5rFHnHCGLUnBIw1m347Jb5e363IY8CyaDEukay3UT6IEtwaHjNGB46HYqSq3KT8e/exec"
DEFAULT_ISSUE_TRACKER_SHEET_SECRET: str | None = None

# Cấu hình Google Apps Script Web App cho hệ thống khóa bản quyền (chỉ cấu hình trong code / .env, không hiển thị secret ra UI).
DEFAULT_LICENSE_SHEET_URL: str | None = "https://script.google.com/macros/s/AKfycbwuI92tA2T0yGpKKMnL4K_zkvc00LkMVaxLTj8ZKFUT21Tq0C6wiSN_ZJgVq7OoEWyA/exec"
DEFAULT_LICENSE_SIGNING_SECRET: str = "anhtonton"

_active_sync_media_dir: Path | None = None
_active_custom_media_dir: Path | None = None
_runtime_electron_bridge_url: str | None = None
_runtime_electron_bridge_token: str | None = None


def set_electron_bridge_credentials(url: str | None, token: str | None) -> None:
    """Register local Electron bridge endpoint & session token at runtime (used in dev/packaged mode)."""
    global _runtime_electron_bridge_url, _runtime_electron_bridge_token
    clean_url = (url or "").strip().rstrip("/")
    clean_token = (token or "").strip()
    if clean_url.startswith("http://127.0.0.1:") and clean_token:
        _runtime_electron_bridge_url = clean_url
        _runtime_electron_bridge_token = clean_token
    else:
        _runtime_electron_bridge_url = None
        _runtime_electron_bridge_token = None


def get_electron_bridge_credentials() -> tuple[str | None, str | None]:
    """Return (bridge_url, bridge_token) from runtime registration or environment settings."""
    if _runtime_electron_bridge_url and _runtime_electron_bridge_token:
        return _runtime_electron_bridge_url, _runtime_electron_bridge_token
    settings = get_settings()
    env_url = (settings.electron_bridge_url or "").strip().rstrip("/")
    env_tok = (settings.electron_bridge_token or "").strip()
    if env_url.startswith("http://127.0.0.1:") and env_tok:
        return env_url, env_tok
    return None, None


def set_active_sync_media_dir(path: Path | str | None) -> Path | None:
    """Point resolved_media_dir directly into the chosen Google Drive sync folder's media/ subfolder."""
    global _active_sync_media_dir
    if path is None or str(path).strip() == "":
        _active_sync_media_dir = None
        return None
    resolved = Path(path).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    _active_sync_media_dir = resolved
    return resolved


def get_active_sync_media_dir() -> Path | None:
    return _active_sync_media_dir


def set_active_custom_media_dir(path: Path | str | None) -> Path | None:
    """Override resolved_media_dir with a user-selected Content & Media storage directory."""
    global _active_custom_media_dir
    if path is None or str(path).strip() == "":
        _active_custom_media_dir = None
        return None
    resolved = Path(str(path).strip()).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    _active_custom_media_dir = resolved
    return resolved


def get_active_custom_media_dir() -> Path | None:
    return _active_custom_media_dir


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AutoReel Studio"
    app_edition: str = "lite"
    app_version: str = "1.0.0-lite"
    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8766

    app_data_dir: str | None = None
    tools_dir: str | None = None
    database_url: str = "sqlite:///./data/anhtonton.db"
    media_dir: str = "./data/media"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    max_concurrent_video_jobs: int = 2
    meta_graph_api_version: str = "v21.0"
    meta_reels_graph_api_version: str = "v27.0"
    meta_graph_timeout_seconds: float = 20.0
    default_expected_tokens_per_page: int = 1
    story_upload_api_url: str = "https://storage.igallery.blog/api/v1/files"
    issue_tracker_sheet_url: str | None = DEFAULT_ISSUE_TRACKER_SHEET_URL
    issue_tracker_sheet_secret: str | None = DEFAULT_ISSUE_TRACKER_SHEET_SECRET
    license_sheet_url: str | None = DEFAULT_LICENSE_SHEET_URL
    license_signing_secret: str = DEFAULT_LICENSE_SIGNING_SECRET
    license_enforcement_enabled: bool = True
    license_offline_grace_hours: int = 24
    license_check_cache_seconds: int = 120
    electron_bridge_url: str | None = None
    electron_bridge_token: str | None = None
    encryption_key: str | None = None

    def model_post_init(self, __context: object) -> None:
        if not self.app_name or self.app_name.strip() == "Anhtonton Studio":
            object.__setattr__(self, "app_name", "AutoReel Studio")

    @property
    def resolved_app_data_root(self) -> Path:
        if self.app_data_dir and self.app_data_dir.strip():
            root = Path(self.app_data_dir.strip()).resolve()
            root.mkdir(parents=True, exist_ok=True)
            return root
        return BACKEND_ROOT

    @property
    def resolved_database_path(self) -> Path | None:
        prefix = "sqlite:///"
        if not self.database_url.startswith(prefix):
            return None
        raw_path = self.database_url[len(prefix) :]
        if raw_path == ":memory:":
            return None
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            db_path = (self.resolved_app_data_root / db_path).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return db_path

    @property
    def resolved_database_url(self) -> str:
        db_path = self.resolved_database_path
        if db_path is None:
            return self.database_url
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def resolved_local_media_dir(self) -> Path:
        path = Path(self.media_dir)
        if not path.is_absolute():
            path = (self.resolved_app_data_root / path).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_media_dir(self) -> Path:
        if _active_sync_media_dir is not None:
            _active_sync_media_dir.mkdir(parents=True, exist_ok=True)
            return _active_sync_media_dir
        if _active_custom_media_dir is not None:
            _active_custom_media_dir.mkdir(parents=True, exist_ok=True)
            return _active_custom_media_dir
        return self.resolved_local_media_dir

    @property
    def resolved_local_cache_dir(self) -> Path:
        # Always keep thumbnails & transient previews on local app cache so custom/Drive media folders stay clean
        if _active_sync_media_dir is not None or _active_custom_media_dir is not None:
            cache_dir = self.resolved_app_data_root / "data" / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            return cache_dir
        return self.resolved_local_media_dir

    @property
    def resolved_backups_dir(self) -> Path:
        path = self.resolved_app_data_root / "data" / "backups"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_logs_dir(self) -> Path:
        path = self.resolved_app_data_root / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_reels_download_dir(self) -> Path:
        path = self.resolved_media_dir / "reels_download"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_thumbs_dir(self) -> Path:
        path = self.resolved_local_cache_dir / ".thumbs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_story_dir(self) -> Path:
        path = self.resolved_media_dir / "story"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_dir(self) -> Path:
        path = self.resolved_media_dir / "studio"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_filters_dir(self) -> Path:
        path = self.resolved_studio_dir / "filters"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_previews_dir(self) -> Path:
        if _active_sync_media_dir is not None or _active_custom_media_dir is not None:
            path = self.resolved_local_cache_dir / "studio_previews"
        else:
            path = self.resolved_studio_dir / ".previews"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_icons_dir(self) -> Path:
        path = self.resolved_studio_dir / "icons"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_outros_dir(self) -> Path:
        path = self.resolved_studio_dir / "outros"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_outputs_dir(self) -> Path:
        path = self.resolved_studio_dir / "outputs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_studio_tools_dir(self) -> Path:
        if self.tools_dir and self.tools_dir.strip():
            path = Path(self.tools_dir.strip()).resolve()
        else:
            path = (self.resolved_app_data_root / "tools").resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
