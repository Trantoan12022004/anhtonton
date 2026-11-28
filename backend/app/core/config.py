from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Anhtonton Studio"
    app_version: str = "0.1.0"
    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8765

    database_url: str = "sqlite:///./data/anhtonton.db"
    media_dir: str = "./data/media"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    max_concurrent_video_jobs: int = 2
    meta_graph_api_version: str = "v21.0"
    meta_graph_timeout_seconds: float = 20.0
    default_expected_tokens_per_page: int = 3
    agy_cli_path: str = "agy"
    story_upload_api_url: str = "https://storage.igallery.blog/api/v1/files"
    encryption_key: str | None = None

    @property
    def resolved_database_url(self) -> str:
        prefix = "sqlite:///"
        if not self.database_url.startswith(prefix):
            return self.database_url
        raw_path = self.database_url[len(prefix) :]
        if raw_path == ":memory:":
            return self.database_url
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            db_path = (BACKEND_ROOT / db_path).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def resolved_media_dir(self) -> Path:
        path = Path(self.media_dir)
        if not path.is_absolute():
            path = (BACKEND_ROOT / path).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_reels_download_dir(self) -> Path:
        path = self.resolved_media_dir / "reels_download"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def resolved_thumbs_dir(self) -> Path:
        path = self.resolved_media_dir / ".thumbs"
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
        path = (BACKEND_ROOT / "tools").resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
