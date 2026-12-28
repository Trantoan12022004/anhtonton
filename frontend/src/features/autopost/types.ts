export type AutoPostMode = "normal" | "repost" | "top_views" | "latest_posts";
export type RepostSortMode = "top_views" | "latest";
export type RepostSourceKind = "fb_reel" | "autopost_history" | "content_warehouse";
export type CommentMode = "after_all" | "immediate";
export type TokenDistributionMode = "round_robin" | "priority_failover" | "daily_single_token";
export type ContentPickStrategy = "order_asc" | "newest" | "oldest" | "random";
export type AvatarCropMode = "square_center" | "original_frame";
export type CampaignStatus =
  | "scheduled"
  | "queued"
  | "running"
  | "paused"
  | "completed"
  | "partial"
  | "failed"
  | "cancelled";
export type AutoPostItemStatus =
  | "pending"
  | "uploading"
  | "published"
  | "failed"
  | "skipped"
  | "deleted";
export type AutoPostErrorType = "none" | "token_error" | "page_error" | "transient";
export type RuntimeActivityType =
  | "idle"
  | "queued"
  | "paused"
  | "downloading"
  | "setting_avatar"
  | "publishing"
  | "commenting"
  | "delay_avatar"
  | "delay_post"
  | "delay_comment"
  | "delay_hourly_quota";
export type ItemActivePhase =
  | "idle"
  | "downloading"
  | "setting_avatar"
  | "publishing"
  | "commenting"
  | "waiting_avatar"
  | "waiting_post"
  | "waiting_comment"
  | "waiting_quota";

export interface AutoPostSettings {
  default_cooldown_hours: number;
  default_top_views_limit: number;
  default_comment_enabled: boolean;
  default_comment_prefix: string;
  default_comment_mode: CommentMode;
  default_is_ai_generated: boolean;
  default_strip_link_from_caption?: boolean;
  delay_min_seconds: number;
  delay_max_seconds: number;
  comment_delay_min_seconds: number;
  comment_delay_max_seconds: number;
  max_posts_per_token_per_hour: number;
  token_distribution_mode: TokenDistributionMode;
  error_368_token_lock_threshold: number;
  auto_delete_suspended_pages?: boolean;
  auto_set_avatar_on_first_post: boolean;
  avatar_crop_mode: AvatarCropMode;
  avatar_delay_min_seconds: number;
  avatar_delay_max_seconds: number;
  proxy_enabled: boolean;
  proxy_configured: boolean;
  proxy_host: string | null;
  proxy_port: number | null;
  proxy_username: string | null;
  proxy_masked: string | null;
  updated_at: string;
}

export interface AutoPostSettingsUpdatePayload {
  default_cooldown_hours?: number;
  default_top_views_limit?: number;
  default_comment_enabled?: boolean;
  default_comment_prefix?: string;
  default_comment_mode?: CommentMode;
  default_is_ai_generated?: boolean;
  default_strip_link_from_caption?: boolean;
  delay_min_seconds?: number;
  delay_max_seconds?: number;
  comment_delay_min_seconds?: number;
  comment_delay_max_seconds?: number;
  max_posts_per_token_per_hour?: number;
  token_distribution_mode?: TokenDistributionMode;
  error_368_token_lock_threshold?: number;
  auto_delete_suspended_pages?: boolean;
  auto_set_avatar_on_first_post?: boolean;
  avatar_crop_mode?: AvatarCropMode;
  avatar_delay_min_seconds?: number;
  avatar_delay_max_seconds?: number;
  proxy_enabled?: boolean;
  proxy_raw?: string | null;
  clear_proxy?: boolean;
}

export interface AutoPostProxyTestResponse {
  ok: boolean;
  outbound_ip: string | null;
  latency_ms: number | null;
  meta_reachable: boolean;
  meta_latency_ms: number | null;
  proxy_masked: string | null;
  message: string;
}

export interface AutoPostTokenGroup {
  id: number;
  name: string;
  color: string;
  token_count: number;
  active_token_count: number;
  locked_token_count: number;
  unique_page_count: number;
}

export interface AutoPostTokenOption {
  id: number;
  name: string;
  group_id: number | null;
  group_name: string | null;
  is_locked: boolean;
  page_count: number;
  used_today?: boolean;
  last_auto_post_date?: string | null;
  last_auto_post_campaign_id?: number | null;
  days_rested?: number | null;
}

export interface AutoPostPageGroup {
  id: number;
  name: string;
  color: string;
  page_count: number;
}

export interface AutoPostTargetPage {
  id: number;
  fb_page_id: string;
  name: string;
  avatar_url: string | null;
  page_group_id: number | null;
  page_group_name: string | null;
  page_group_color: string | null;
  effective_status: string;
  effective_label: string;
  can_manual_unlock: boolean;
  remaining_minutes: number | null;
  lock_reason: string | null;
  token_id_for_group: number | null;
  token_name_for_group: string | null;
  token_locked_for_group: boolean;
  primary_token_id: number | null;
  primary_token_name: string | null;
  backup_token_names: string[];
  linked_token_ids?: number[];
  active_token_count: number;
  total_token_count: number;
  eligible_for_post: boolean;
  ineligible_reason: string | null;
  in_active_campaign?: boolean;
  active_campaign_id?: number | null;
  active_campaign_name?: string | null;
  active_campaign_status?: string | null;
  reels_count: number;
  total_reel_views: number;
  views_delta_24h?: number;
  viral_reels_count?: number;
  followers_count?: number;
  owned_content_count: number;
}

export interface AutoPostTargetsResponse {
  token_groups: AutoPostTokenGroup[];
  tokens?: AutoPostTokenOption[];
  page_groups: AutoPostPageGroup[];
  selected_token_group_id: number | null;
  pages: AutoPostTargetPage[];
}

export interface PageTopViewItem {
  reel_id: number | null;
  fb_reel_id: string | null;
  page_id: number;
  page_name: string;
  source_kind: RepostSourceKind;
  source_item_id: number | null;
  title: string | null;
  description: string | null;
  permalink_url: string | null;
  thumbnail_url: string | null;
  views: number;
  views_delta_24h: number;
  likes: number;
  comments: number;
  shares: number;
  published_at: string | null;
  is_viral: boolean;
  has_local_content: boolean;
  content_item_id: number | null;
  video_path: string | null;
  video_exists: boolean;
  can_auto_download: boolean;
  caption: string;
  first_chapter_url: string;
  posted_count: number;
  last_posted_at: string | null;
}

export interface PageTopViewsResponse {
  page_id: number;
  page_name: string;
  fb_page_id: string;
  effective_status: string;
  effective_label: string;
  remaining_minutes: number | null;
  limit: number;
  period: "7d" | "30d" | "all";
  sort_by: RepostSortMode;
  items: PageTopViewItem[];
}

export interface ImportTopViewLocalPayload {
  manual_video_path?: string | null;
  caption?: string | null;
  first_chapter_url?: string | null;
}

export interface ImportTopViewLocalResponse {
  reel_id: number;
  content_item_id: number;
  video_path: string;
  caption: string;
  first_chapter_url: string;
  message: string;
}

export interface AutoPostPairInput {
  page_id: number;
  content_item_id: number;
  caption_override?: string | null;
  first_chapter_url_override?: string | null;
}

export interface AutoPostPreviewPayload {
  token_group_id?: number | null;
  preferred_token_id?: number | null;
  token_distribution_mode?: TokenDistributionMode | null;
  page_ids?: number[];
  page_group_ids?: number[];
  content_item_ids?: number[];
  content_project_id?: string | null;
  content_origin_mode?: string | null;
  content_preset_name?: string | null;
  content_batch_id?: string | null;
  content_search?: string | null;
  content_pick_strategy?: ContentPickStrategy;
  explicit_pairs?: AutoPostPairInput[];
  comment_enabled?: boolean;
  comment_prefix?: string;
  strip_link_from_caption?: boolean;
}

export interface AutoPostPreviewRow {
  page_id: number;
  page_name: string;
  page_group_name: string | null;
  token_id: number | null;
  token_name: string | null;
  backup_token_names: string[];
  content_item_id: number | null;
  content_title: string | null;
  source_id: number | null;
  video_filename: string | null;
  caption_preview: string;
  comment_preview: string | null;
  ready: boolean;
  warning: string | null;
}

export interface AutoPostPreviewResponse {
  token_group_id: number | null;
  token_group_name: string | null;
  token_distribution_mode?: TokenDistributionMode;
  ready_count: number;
  blocked_count: number;
  unmatched_pages_count: number;
  rows: AutoPostPreviewRow[];
}

export interface AutoPostCampaignCreatePayload {
  name?: string | null;
  token_group_id?: number | null;
  preferred_token_id?: number | null;
  token_distribution_mode?: TokenDistributionMode | null;
  pairs: AutoPostPairInput[];
  cooldown_hours?: number | null;
  comment_enabled?: boolean;
  comment_prefix?: string;
  comment_mode?: CommentMode;
  is_ai_generated?: boolean;
  strip_link_from_caption?: boolean;
  delay_min_seconds?: number | null;
  delay_max_seconds?: number | null;
  scheduled_at?: string | null;
}

export interface AutoPostSingleRepostPayload {
  page_id: number;
  token_group_id?: number | null;
  token_distribution_mode?: TokenDistributionMode | null;
  content_item_id?: number | null;
  reel_id?: number | null;
  source_item_id?: number | null;
  mode_hint?: "repost" | "top_views" | "latest_posts" | null;
  caption_override?: string | null;
  first_chapter_url_override?: string | null;
  comment_enabled?: boolean;
  comment_prefix?: string;
  comment_mode?: CommentMode;
  is_ai_generated?: boolean;
  strip_link_from_caption?: boolean;
  cooldown_hours?: number | null;
  scheduled_at?: string | null;
}

export interface BulkTopViewRepostPayload {
  token_group_id?: number | null;
  token_distribution_mode?: TokenDistributionMode | null;
  selection_mode?: RepostSortMode;
  period?: "7d" | "30d" | "all";
  page_ids?: number[];
  page_group_id?: number | null;
  comment_enabled?: boolean;
  comment_prefix?: string;
  comment_mode?: CommentMode;
  is_ai_generated?: boolean;
  strip_link_from_caption?: boolean;
  cooldown_hours?: number | null;
  delay_min_seconds?: number | null;
  delay_max_seconds?: number | null;
  scheduled_at?: string | null;
}

export interface BulkTopViewPreviewRow {
  page_id: number;
  page_name: string;
  page_group_name: string | null;
  token_id?: number | null;
  token_name?: string | null;
  effective_status: string;
  effective_label: string;
  eligible: boolean;
  skip_reason: string | null;
  source_kind?: RepostSourceKind | null;
  reel_id: number | null;
  fb_reel_id: string | null;
  content_item_id?: number | null;
  published_at?: string | null;
  views: number;
  has_local_video: boolean;
  will_auto_download: boolean;
  caption_preview: string;
  first_chapter_url: string;
  permalink_url: string | null;
}

export interface BulkTopViewPreviewResponse {
  token_group_id: number | null;
  token_group_name: string | null;
  token_distribution_mode?: TokenDistributionMode;
  selection_mode?: RepostSortMode;
  period: string;
  total_pages: number;
  eligible_count: number;
  ready_local_count: number;
  auto_download_count: number;
  skipped_locked_count: number;
  skipped_no_reel_count: number;
  rows: BulkTopViewPreviewRow[];
}

export interface AutoPostItem {
  id: number;
  campaign_id: number;
  page_id: number;
  page_name: string;
  fb_page_id: string;
  token_id: number | null;
  token_name: string | null;
  content_item_id: number | null;
  content_title: string | null;
  source_id: number | null;
  reel_id: number | null;
  video_path: string;
  video_filename: string;
  caption_used: string;
  first_chapter_url: string;
  comment_text: string | null;
  is_repost: boolean;
  status: AutoPostItemStatus;
  fb_reel_id: string | null;
  permalink_url: string | null;
  comment_id: string | null;
  comment_error: string | null;
  avatar_updated: boolean;
  avatar_error: string | null;
  error_type: AutoPostErrorType;
  error_message: string | null;
  published_at: string | null;
  created_at: string;
  active_phase: ItemActivePhase;
  progress_percent: number | null;
  estimated_total_seconds: number | null;
  estimated_remaining_seconds: number | null;
  delay_remaining_seconds: number | null;
  delay_total_seconds: number | null;
  stage_label: string | null;
  failover_note: string | null;
}

export interface AutoPostCampaign {
  id: number;
  name: string;
  mode: AutoPostMode;
  token_group_id: number | null;
  token_group_name: string | null;
  cooldown_hours: number;
  comment_enabled: boolean;
  comment_prefix: string;
  comment_mode?: CommentMode;
  is_ai_generated: boolean;
  strip_link_from_caption?: boolean;
  token_distribution_mode?: TokenDistributionMode;
  delay_min_seconds: number;
  delay_max_seconds: number;
  scheduled_at: string | null;
  status: CampaignStatus;
  queue_position: number | null;
  total_items: number;
  succeeded_items: number;
  failed_items: number;
  skipped_items: number;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
  runtime_activity: RuntimeActivityType;
  runtime_message: string | null;
  active_item_id: number | null;
  active_progress_percent: number | null;
  active_estimated_remaining_seconds: number | null;
  delay_remaining_seconds: number | null;
  delay_total_seconds: number | null;
  server_time: string | null;
  items: AutoPostItem[];
}
