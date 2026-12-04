export interface DriveCandidate {
  drive_root: string;
  suggested_sync_dir: string;
  already_has_data: boolean;
}

export interface SyncCounts {
  tokens: number;
  pages: number;
  content_items: number;
  presets: number;
  stories: number;
  site_issues: number;
  campaigns: number;
}

export interface SyncManifest {
  revision: number;
  updated_at: string | null;
  device_name: string | null;
  counts: SyncCounts;
}

export type SyncStateKind =
  | "not_configured"
  | "dir_missing"
  | "in_sync"
  | "drive_newer"
  | "local_only"
  | "empty_drive";

export interface SyncStatus {
  configured: boolean;
  sync_dir: string | null;
  sync_dir_exists: boolean;
  media_dir: string;
  device_name: string;
  auto_sync_enabled: boolean;
  local_revision: number;
  drive_revision: number;
  state: SyncStateKind;
  last_synced_at: string | null;
  last_sync_direction: "save" | "load" | string | null;
  last_error: string | null;
  drive_manifest: SyncManifest | null;
  local_counts: SyncCounts;
  has_backup: boolean;
  latest_backup_name: string | null;
}

export interface SyncConfigUpdatePayload {
  sync_dir?: string | null;
  clear_sync_dir?: boolean;
  device_name?: string | null;
  auto_sync_enabled?: boolean;
  auto_load_if_exists?: boolean;
}

export interface SyncActionResult {
  action: "saved" | "loaded" | "noop" | "restored" | string;
  message: string;
  revision: number;
  copied_external_files: number;
  backup_path: string | null;
  status: SyncStatus;
}
