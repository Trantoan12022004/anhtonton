from pydantic import BaseModel


class DatabaseStatus(BaseModel):
    connected: bool
    engine: str
    journal_mode: str | None = None
    error: str | None = None


class FfmpegStatus(BaseModel):
    available: bool
    binary: str
    version: str | None = None
    error: str | None = None


class ModuleSummary(BaseModel):
    id: str
    name: str
    status: str
    description: str


class HealthResponse(BaseModel):
    status: str
    app_name: str
    app_version: str
    environment: str
    python_version: str
    os: str
    media_dir: str
    max_concurrent_video_jobs: int
    database: DatabaseStatus
    ffmpeg: FfmpegStatus
    modules: list[ModuleSummary]
