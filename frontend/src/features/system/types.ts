export interface DatabaseStatus {
  connected: boolean;
  engine: string;
  journal_mode: string | null;
  error: string | null;
}

export interface FfmpegStatus {
  available: boolean;
  binary: string;
  version: string | null;
  error: string | null;
}

export interface ModuleSummary {
  id: string;
  name: string;
  status: "active" | "planned" | string;
  description: string;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  app_version: string;
  environment: string;
  python_version: string;
  os: string;
  media_dir: string;
  max_concurrent_video_jobs: number;
  database: DatabaseStatus;
  ffmpeg: FfmpegStatus;
  modules: ModuleSummary[];
}
