export interface TokenGroup {
  id: number;
  name: string;
  description: string | null;
  color: string;
  sort_order: number;
  token_count: number;
  locked_token_count: number;
  total_page_links: number;
  unique_page_count: number;
  duplicate_page_ids_in_group: string[];
  created_at: string;
  updated_at: string;
}

export interface TokenGroupCreatePayload {
  name: string;
  description?: string | null;
  color?: string;
  sort_order?: number;
}

export interface TokenGroupUpdatePayload {
  name?: string;
  description?: string | null;
  color?: string;
  sort_order?: number;
}

export interface InsightMetricSample {
  name: string;
  period: string;
  value: unknown;
  end_time: string | null;
}

export interface PostCheckResult {
  status: "passed" | "failed" | "skipped";
  fb_page_id: string | null;
  page_name: string | null;
  post_id: string | null;
  published: boolean;
  deleted: boolean;
  message: string;
  error_code: number | null;
  checked_at: string;
}

export interface InsightsCheckResult {
  status: "passed" | "failed" | "skipped";
  fb_page_id: string | null;
  page_name: string | null;
  metrics_tested: string[];
  sample_metrics: InsightMetricSample[];
  message: string;
  error_code: number | null;
  checked_at: string;
}

export interface FbTokenItem {
  id: number;
  group_id: number | null;
  group_name: string | null;
  group_color: string | null;
  name: string;
  app_label: string | null;
  masked_token: string;
  fb_user_id: string | null;
  fb_user_name: string | null;
  granted_scopes: string[];
  missing_recommended_scopes: string[];
  status: string;
  is_locked: boolean;
  locked_at: string | null;
  lock_reason: string | null;
  last_error: string | null;
  last_synced_at: string | null;
  last_auto_post_date?: string | null;
  last_auto_post_campaign_id?: number | null;
  last_auto_post_at?: string | null;
  used_today?: boolean;
  days_rested?: number | null;
  page_count: number;
  enabled_page_count: number;
  post_check_status: "untested" | "passed" | "failed" | string;
  post_check_page_id: string | null;
  post_check_message: string | null;
  post_checked_at: string | null;
  insights_check_status: "untested" | "passed" | "failed" | string;
  insights_check_page_id: string | null;
  insights_check_message: string | null;
  insights_sample: InsightMetricSample[];
  insights_checked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TokenCreatePayload {
  name: string;
  access_token: string;
  group_id?: number | null;
  app_label?: string | null;
}

export interface TokenUpdatePayload {
  name?: string;
  group_id?: number | null;
  clear_group?: boolean;
  app_label?: string | null;
}

export interface TokenSyncResponse {
  success: boolean;
  token: FbTokenItem;
  synced_page_count: number;
  added_page_count: number;
  removed_page_count: number;
  locked_now: boolean;
  error: string | null;
  warning: string | null;
}

export interface GroupSyncResponse {
  group_id: number;
  group_name: string;
  total_tokens: number;
  synced_count: number;
  failed_count: number;
  skipped_locked_count: number;
  results: TokenSyncResponse[];
}

export type PostVerifyMode = "unpublished" | "public";

export interface TokenVerifyPayload {
  fb_page_id?: string | null;
  test_post: boolean;
  post_mode: PostVerifyMode;
  auto_delete_post: boolean;
  test_insights: boolean;
  auto_lock_on_error: boolean;
}

export interface TokenVerifyResponse {
  token_id: number;
  token_name: string;
  success: boolean;
  skipped: boolean;
  skip_reason: string | null;
  locked_now: boolean;
  post_check: PostCheckResult | null;
  insights_check: InsightsCheckResult | null;
  token: FbTokenItem;
}

export interface TokenBatchVerifyPayload {
  token_ids?: number[] | null;
  group_id?: number | null;
  include_locked: boolean;
  test_post: boolean;
  post_mode: PostVerifyMode;
  auto_delete_post: boolean;
  test_insights: boolean;
  auto_lock_on_error: boolean;
}

export interface TokenBatchVerifyResponse {
  total_requested: number;
  checked_count: number;
  passed_count: number;
  failed_count: number;
  locked_count: number;
  skipped_locked_count: number;
  results: TokenVerifyResponse[];
}

export interface TokenUnlockPayload {
  verify_after_unlock: boolean;
  fb_page_id?: string | null;
  test_post?: boolean;
  post_mode?: PostVerifyMode;
  auto_delete_post?: boolean;
  test_insights?: boolean;
  auto_lock_on_error?: boolean;
}

export interface TokenUnlockResponse {
  token: FbTokenItem;
  verify_result: TokenVerifyResponse | null;
}

export interface TokenPageLink {
  link_id: number;
  page_id: number;
  fb_page_id: string;
  name: string;
  category: string | null;
  avatar_url: string | null;
  followers_count: number;
  fan_count: number;
  tasks: string[];
  is_enabled: boolean;
  priority: number;
  role_label: string;
  duplicate_in_group: boolean;
  last_synced_at: string | null;
}

export interface TokenPromotePrimaryResponse {
  token_id: number;
  token_name: string;
  updated_pages_count: number;
  message: string;
}

export interface TokenDailyUsageResetResponse {
  reset_count: number;
  message: string;
}

export interface PageTokenAssignment {
  token_id: number;
  token_name: string;
  group_id: number | null;
  group_name: string | null;
  group_color: string | null;
  app_label: string | null;
  is_enabled: boolean;
  priority: number;
  role_label: string;
  is_locked: boolean;
  locked_at: string | null;
  post_check_status: string;
  insights_check_status: string;
  tasks: string[];
}

export interface PageMasterItem {
  id: number;
  fb_page_id: string;
  name: string;
  category: string | null;
  avatar_url: string | null;
  avatar_auto_set_at: string | null;
  followers_count: number;
  fan_count: number;
  token_count: number;
  enabled_token_count: number;
  active_token_count: number;
  locked_token_count: number;
  expected_token_count: number;
  coverage_status: "complete" | "missing" | "excess_or_duplicate";
  duplicate_group_names: string[];
  missing_group_names: string[];
  assignments: PageTokenAssignment[];
}

export interface PagesOverviewResponse {
  expected_token_count: number;
  total_pages: number;
  complete_count: number;
  missing_count: number;
  excess_or_duplicate_count: number;
  pages_with_locked_tokens: number;
  pages: PageMasterItem[];
}

// --- Business Manager Read-Only Directory & Local Exclusion ---

export interface BmConnection {
  id: number;
  name: string;
  business_id: string;
  business_name: string;
  admin_fb_user_id: string;
  admin_fb_user_name: string;
  admin_role: string;
  is_human_admin: boolean;
  masked_token: string;
  granted_scopes: string[];
  status: string;
  is_locked: boolean;
  lock_reason: string | null;
  last_error: string | null;
  last_synced_at: string | null;
  total_system_users: number;
  total_pages: number;
  unassigned_pages_count: number;
  excluded_pages_count: number;
  created_at: string;
  updated_at: string;
}

export interface BmSyncResponse {
  connection: BmConnection;
  system_users_count: number;
  pages_count: number;
  unassigned_pages_count: number;
  excluded_pages_count: number;
  message: string;
}

export interface BmSystemUserPageAsset {
  fb_page_id: string;
  name: string;
  followers_count: number;
  ownership_type: string;
  tasks: string[];
  is_excluded: boolean;
}

export interface BmSystemUser {
  id: number;
  bm_id: number;
  fb_system_user_id: string;
  name: string;
  role: string;
  meta_created_time: string | null;
  pages_count: number;
  pages: BmSystemUserPageAsset[];
  last_synced_at: string | null;
}

export interface BmPageAssignedUser {
  fb_system_user_id: string;
  name: string;
  role: string;
  tasks: string[];
}

export interface BmPageItem {
  id: number;
  bm_id: number;
  fb_page_id: string;
  name: string;
  category: string | null;
  avatar_url: string | null;
  followers_count: number;
  fan_count: number;
  ownership_type: string;
  assigned_users: BmPageAssignedUser[];
  assigned_count: number;
  is_unassigned: boolean;
  is_excluded: boolean;
  excluded_at: string | null;
  excluded_reason: string | null;
  last_synced_at: string | null;
}

// --- Safe Bulk Page Assign to Token ---

export type PageAssignPace = "batch_fast" | "safe" | "ultra_safe";
export type PageAssignDistributionMode = "all_to_all" | "distribute_balanced";

export interface AssignablePageItem {
  fb_page_id: string;
  page_id: number | null;
  name: string;
  avatar_url: string | null;
  followers_count: number;
  bm_id: number | null;
  bm_name: string | null;
  business_id: string | null;
  ownership_type: string | null;
  is_excluded: boolean;
  linked_token_ids: number[];
  assigned_su_ids: string[];
}

export interface AssignableTokenItem {
  token_id: number;
  token_name: string;
  group_name: string | null;
  group_color: string | null;
  fb_user_id: string | null;
  is_locked: boolean;
  page_count: number;
  can_remote_assign: boolean;
  remote_assign_via: string | null;
  bm_conn_id: number | null;
  business_id: string | null;
}

export interface AssignableCatalogResponse {
  pages: AssignablePageItem[];
  tokens: AssignableTokenItem[];
  has_active_bm_admin: boolean;
}

export interface PageAssignPreviewPair {
  fb_page_id: string;
  page_name: string;
  token_id: number;
  token_name: string;
  fb_user_id: string | null;
  already_assigned: boolean;
  can_remote_assign: boolean;
  remote_assign_via: string | null;
  business_id: string | null;
}

export interface PageAssignPreviewResponse {
  pairs: PageAssignPreviewPair[];
  total_requested_pairs: number;
  new_pairs_count: number;
  already_assigned_count: number;
  remote_supported_count: number;
  missing_bm_count: number;
  skipped_by_cap_count: number;
  distribution_mode: PageAssignDistributionMode;
  max_pages_per_token: number;
  max_pairs_per_job: number;
  exceeds_batch_limit: boolean;
  estimated_seconds_batch_fast: number;
  estimated_seconds_safe: number;
  estimated_seconds_ultra_safe: number;
  warnings: string[];
}

export interface PageAssignExecutePayload {
  fb_page_ids: string[];
  token_ids: number[];
  tasks: string[];
  pace_preset: PageAssignPace;
  distribution_mode?: PageAssignDistributionMode;
  max_pages_per_token?: number;
  auto_sync_tokens?: boolean;
}

export interface PageAssignItemResult {
  fb_page_id: string;
  page_name: string;
  token_id: number;
  token_name: string;
  status: "succeeded" | "failed" | "skipped";
  remote_assigned: boolean;
  error_code: number | null;
  via: string | null;
  message: string;
}

export interface PageAssignJob {
  id: number;
  pace_preset: PageAssignPace | string;
  tasks: string[];
  status: "pending" | "running" | "completed" | "failed" | "cancelled" | string;
  total_items: number;
  processed_items: number;
  succeeded_items: number;
  failed_items: number;
  skipped_items: number;
  current_page_name: string | null;
  current_token_name: string | null;
  results: PageAssignItemResult[];
  error_summary: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

// --- BM Apps & 1-Click Auto-Provision System User Token (Way 2) ---

export interface BmAppItem {
  id: number;
  bm_id: number;
  fb_app_id: string;
  name: string;
  ownership_type: string;
  link: string | null;
  icon_url: string | null;
  has_app_secret: boolean;
  masked_app_secret: string | null;
  app_secret_verified: boolean;
  last_synced_at: string | null;
}

export interface BmAutoProvisionTokenPayload {
  fb_app_id: string;
  app_secret?: string | null;
  save_app_secret?: boolean;
  app_name?: string | null;
  system_user_mode: "create" | "existing";
  new_system_user_name?: string | null;
  new_system_user_role?: "EMPLOYEE" | "ADMIN";
  existing_system_user_id?: string | null;
  token_name?: string | null;
  group_id?: number | null;
  scopes: string[];
  assign_pages_mode: "none" | "unassigned_n" | "explicit";
  assign_page_count?: number;
  fb_page_ids?: string[];
  tasks?: string[];
  pace_preset?: PageAssignPace;
  auto_sync_tokens?: boolean;
}

export interface BmAutoProvisionTokenResponse {
  token: FbTokenItem;
  system_user_id: string;
  system_user_name: string;
  system_user_created: boolean;
  fb_app_id: string;
  masked_generated_token: string;
  assign_job: PageAssignJob | null;
  assigned_pages_queued: number;
  warnings: string[];
  message: string;
}

export type TokenErrorEventType =
  | "page_suspended_purged"
  | "page_suspended_locked"
  | "page_access_lost"
  | "token_locked"
  | "page_error_368";

export interface TokenErrorLogItem {
  id: number;
  event_type: TokenErrorEventType | string;
  source: string;
  token_id: number | null;
  token_name: string | null;
  fb_page_id: string | null;
  page_name: string | null;
  campaign_id: number | null;
  error_code: number | null;
  error_subcode: number | null;
  error_message: string;
  action_taken: string;
  created_at: string;
}

export interface TokenErrorLogListResponse {
  total: number;
  purged_pages_count: number;
  token_locked_count: number;
  page_368_count: number;
  access_lost_count: number;
  items: TokenErrorLogItem[];
}

export interface TokenErrorLogClearResponse {
  deleted_count: number;
  message: string;
}
