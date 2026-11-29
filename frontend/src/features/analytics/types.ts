export type PageStatusType =
  | "ready"
  | "partial_token_lock"
  | "locked_by_token"
  | "locked_manual"
  | "locked_post_cooldown"
  | "locked_post_error"
  | "unavailable";

export interface PageGroup {
  id: number;
  name: string;
  description: string | null;
  color: string;
  sort_order: number;
  page_count: number;
  ready_count: number;
  locked_count: number;
  total_reel_views: number;
  created_at: string;
  updated_at: string;
}

export interface PageGroupPayload {
  name: string;
  description?: string | null;
  color?: string;
  sort_order?: number;
}

export interface TokenLockNote {
  token_id: number;
  token_name: string;
  group_name: string | null;
  lock_source: string | null;
  lock_reason: string | null;
  locked_at: string | null;
  note: string;
}

export interface PageEffectiveStatus {
  status: PageStatusType;
  label: string;
  can_manual_unlock: boolean;
  active_token_count: number;
  total_enabled_token_count: number;
  locked_tokens: TokenLockNote[];
  lock_type: string;
  locked_at: string | null;
  locked_until: string | null;
  remaining_minutes: number | null;
  lock_reason: string | null;
}

export interface AnalyticsPageSummary {
  id: number;
  fb_page_id: string;
  name: string;
  category: string | null;
  avatar_url: string | null;
  page_url: string;
  followers_count: number;
  fan_count: number;
  page_group_id: number | null;
  page_group_name: string | null;
  page_group_color: string | null;
  reels_count: number;
  total_reel_views: number;
  total_reel_engagements: number;
  views_delta_24h: number;
  viral_reels_count: number;
  last_synced_at: string | null;
  last_error: string | null;
  effective_status: PageEffectiveStatus;
}

export interface AnalyticsPagesListResponse {
  total_pages: number;
  ready_count: number;
  partial_token_lock_count: number;
  locked_by_token_count: number;
  locked_manual_count: number;
  locked_cooldown_count: number;
  locked_post_error_count?: number;
  total_reel_views: number;
  total_viral_reels: number;
  pages: AnalyticsPageSummary[];
}

export interface PageVerifyUnlockResponse {
  page: AnalyticsPageSummary;
  verified: boolean;
  unlocked: boolean;
  message: string;
  error: string | null;
}

export interface ReelItem {
  id: number;
  page_id: number;
  fb_reel_id: string;
  description: string | null;
  permalink_url: string | null;
  thumbnail_url: string | null;
  length_seconds: number | null;
  published_at: string | null;
  views: number;
  plays: number;
  replays: number;
  reach: number;
  likes: number;
  comments: number;
  shares: number;
  avg_watch_time_ms: number;
  engagement_rate: number;
  views_delta_last: number;
  views_delta_24h: number;
  is_viral: boolean;
  last_synced_at: string | null;
}

export interface PageDetailResponse {
  page: AnalyticsPageSummary;
  top_reels: ReelItem[];
  reels: ReelItem[];
}

export interface GrowthSeriesMeta {
  data_key: string;
  reel_id: number;
  fb_reel_id: string;
  label: string;
  color: string;
  total_views: number;
  views_delta_24h: number;
  is_viral: boolean;
}

export type GrowthMode = "cumulative" | "delta";
export type GrowthRange = "24h" | "7d" | "30d" | "all";

export interface PageGrowthResponse {
  page_id: number;
  mode: GrowthMode;
  range: GrowthRange;
  snapshot_count: number;
  series: GrowthSeriesMeta[];
  points: Array<Record<string, string | number>>;
}

export interface TopReelItem extends ReelItem {
  page_name: string;
  page_fb_id: string;
  page_avatar_url: string | null;
  page_group_name: string | null;
  page_group_color: string | null;
}

export interface AnalyticsSettings {
  auto_sync_enabled: boolean;
  sync_interval_minutes: number;
  reels_limit_per_page: number;
  last_auto_sync_at: string | null;
  next_auto_sync_at: string | null;
}

export interface AnalyticsSettingsUpdate {
  auto_sync_enabled?: boolean;
  sync_interval_minutes?: number;
  reels_limit_per_page?: number;
}

export interface SyncJob {
  id: number;
  trigger_type: string;
  scope_label: string;
  status: "pending" | "running" | "completed" | "failed" | string;
  total_pages: number;
  processed_pages: number;
  succeeded_pages: number;
  failed_pages: number;
  skipped_pages: number;
  current_page_name: string | null;
  error_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface BulkActionResponse {
  affected_count: number;
  skipped_count: number;
  message: string;
}
