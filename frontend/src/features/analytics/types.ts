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

export interface PageLinkedToken {
  token_id: number;
  token_name: string;
  group_name: string | null;
  group_color: string | null;
  priority: number;
  is_enabled: boolean;
  is_locked: boolean;
  fb_user_id: string | null;
  can_remote_unassign: boolean;
  remote_unassign_via: string | null;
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
  linked_tokens?: PageLinkedToken[];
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

export type SyncModeType = "fast" | "full";

export interface AnalyticsSettings {
  auto_sync_enabled: boolean;
  sync_interval_minutes: number;
  reels_limit_per_page: number;
  default_sync_mode: SyncModeType;
  sync_per_token_concurrency: number;
  last_auto_sync_at: string | null;
  next_auto_sync_at: string | null;
}

export interface AnalyticsSettingsUpdate {
  auto_sync_enabled?: boolean;
  sync_interval_minutes?: number;
  reels_limit_per_page?: number;
  default_sync_mode?: SyncModeType;
  sync_per_token_concurrency?: number;
}

export interface SyncJob {
  id: number;
  trigger_type: string;
  scope_label: string;
  sync_mode?: SyncModeType | string;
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

export type PageDetachMode = "meta_and_local" | "local_only";
export type PageDetachPace = "safe" | "ultra_safe";

export interface PageDetachPreviewPage {
  page_id: number;
  fb_page_id: string;
  page_name: string;
  avatar_url: string | null;
  has_active_autopost: boolean;
  bm_conn_id: number | null;
  business_id: string | null;
  bm_name: string | null;
  bm_ownership_type: string | null;
  can_remove_from_bm: boolean;
  linked_tokens: PageLinkedToken[];
}

export interface PageDetachPreviewToken {
  token_id: number;
  token_name: string;
  group_name: string | null;
  group_color: string | null;
  is_locked: boolean;
  fb_user_id: string | null;
  page_count_in_selection: number;
  remote_supported_count: number;
  remote_unassign_via: string | null;
}

export interface PageDetachPreviewResponse {
  pages: PageDetachPreviewPage[];
  tokens: PageDetachPreviewToken[];
  total_pairs: number;
  remote_supported_pairs: number;
  local_only_pairs: number;
  bm_removable_pages_count: number;
  bm_owned_pages_count: number;
  max_pairs_per_job: number;
  exceeds_batch_limit: boolean;
  estimated_seconds_safe: number;
  estimated_seconds_ultra_safe: number;
  warnings: string[];
}

export interface PageDetachExecutePayload {
  page_ids: number[];
  token_ids?: number[] | null;
  mode: PageDetachMode;
  remove_from_bm?: boolean;
  pace_preset: PageDetachPace;
  purge_orphan_pages?: boolean;
  reason?: string | null;
}

export interface PageDetachItemResult {
  action_type: "token_unassign" | "bm_remove";
  page_id: number;
  fb_page_id: string;
  page_name: string;
  token_id: number | null;
  token_name: string;
  business_id: string | null;
  status: "succeeded" | "failed" | "skipped";
  remote_removed: boolean;
  bm_removed: boolean;
  page_purged: boolean;
  error_code: number | null;
  via: string | null;
  message: string;
}

export interface PageDetachJob {
  id: number;
  mode: PageDetachMode | string;
  remove_from_bm: boolean;
  pace_preset: PageDetachPace | string;
  status: "pending" | "running" | "completed" | "failed" | "cancelled" | string;
  total_items: number;
  processed_items: number;
  succeeded_items: number;
  failed_items: number;
  skipped_items: number;
  current_page_name: string | null;
  current_token_name: string | null;
  results: PageDetachItemResult[];
  error_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface DeletePostItemResult {
  target_id: number;
  page_id: number | null;
  page_name: string;
  fb_object_id: string | null;
  title: string;
  status: "deleted" | "failed" | "skipped";
  removed_on_fb: boolean;
  removed_locally: boolean;
  not_found_on_fb: boolean;
  token_used: string | null;
  error_code: number | null;
  message: string;
}

export interface BulkDeletePostsResponse {
  total_requested: number;
  deleted_count: number;
  failed_count: number;
  skipped_count: number;
  aborted_by_rate_limit: boolean;
  results: DeletePostItemResult[];
  message: string;
}

export type PageRefreshPace = "safe" | "ultra_safe";

export interface PageRefreshPreviewPage {
  page_id: number;
  fb_page_id: string;
  page_name: string;
  avatar_url: string | null;
  reels_count: number;
  total_reel_views: number;
  active_token_count: number;
  token_names: string[];
  has_active_autopost: boolean;
  eligible: boolean;
  skip_reason: string | null;
}

export interface PageRefreshPreviewResponse {
  pages: PageRefreshPreviewPage[];
  total_pages: number;
  eligible_pages: number;
  skipped_pages: number;
  total_reels_to_delete: number;
  estimated_seconds_safe: number;
  estimated_seconds_ultra_safe: number;
  warnings: string[];
}

export interface PageRefreshExecutePayload {
  page_ids: number[];
  pace_preset: PageRefreshPace;
  clear_cooldown_lock?: boolean;
  remove_local_if_missing_on_fb?: boolean;
  reset_avatar_flag?: boolean;
  release_content_ownership?: boolean;
}

export interface PageRefreshItemResult {
  page_id: number;
  fb_page_id: string;
  page_name: string;
  status: "succeeded" | "partial" | "failed" | "skipped";
  reels_total: number;
  reels_deleted: number;
  reels_failed: number;
  cooldown_cleared: boolean;
  avatar_reset: boolean;
  content_released_count: number;
  tokens_used: string[];
  message: string;
}

export interface PageRefreshJob {
  id: number;
  status: "pending" | "running" | "completed" | "partial" | "failed" | "cancelled" | string;
  pace_preset: PageRefreshPace | string;
  reset_avatar_flag: boolean;
  release_content_ownership: boolean;
  clear_cooldown_lock: boolean;
  remove_local_if_missing_on_fb: boolean;
  total_pages: number;
  processed_pages: number;
  succeeded_pages: number;
  failed_pages: number;
  skipped_pages: number;
  total_reels: number;
  deleted_reels: number;
  failed_reels: number;
  skipped_reels: number;
  current_page_name: string | null;
  current_token_name: string | null;
  results: PageRefreshItemResult[];
  error_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}
