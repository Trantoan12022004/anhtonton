export type LicenseStatusCode =
  | "pending"
  | "active"
  | "expired"
  | "revoked"
  | "rejected"
  | "unlicensed";

export type LicenseTier = "trial" | "basic" | "pro" | "studio";

export interface PlanEntitlements {
  auto_reels_daily_limit: number;
  auto_reels_max_urls_per_job: number;
  auto_reels_max_presets_per_job: number;
  max_concurrency: number;
  allow_enhance_hd_fast: boolean;
  allow_ai_subtitles: boolean;
  allow_full_features: boolean;
  stories_daily_limit: number;
  offline_grace_hours: number;
}

export interface UsageWindowStats {
  auto_reels_links: number;
  auto_reels_jobs: number;
  stories_scraped: number;
  videos_rendered: number;
}

export interface UserUsageSummary {
  today: UsageWindowStats;
  last_7d: UsageWindowStats;
  last_30d: UsageWindowStats;
  all_time: UsageWindowStats;
  active_days_30d: number;
  last_active_at: string;
}

export interface AdminLicenseRecord {
  request_id: string;
  machine_id: string;
  device_name: string;
  user_name: string;
  contact: string;
  app_edition: string;
  app_version: string;
  plan_code: string;
  plan_name: string;
  plan_days: number;
  status: LicenseStatusCode;
  requested_at: string;
  activated_at: string;
  expires_at: string;
  revoked_at: string;
  last_seen_at: string;
  user_note: string;
  admin_note: string;
  pending_renewal_plan: string;
  pending_renewal_days: number;
  pending_renewal_at: string;
  tier?: string;
  custom_entitlements_json?: string;
  effective_tier?: LicenseTier;
  effective_entitlements?: PlanEntitlements;
  usage_summary?: UserUsageSummary;
}

export interface AdminPlanItem {
  plan_code: string;
  name: string;
  duration_days: number;
  price_label: string;
  description: string;
  is_active: boolean;
  sort_order: number;
  tier?: LicenseTier;
  entitlements?: PlanEntitlements;
  entitlements_json?: string;
}

export interface AuditLogEntry {
  timestamp: string;
  actor: string;
  action: string;
  machine_id: string;
  detail: string;
}

export interface AdminDashboardResponse {
  ok: boolean;
  server_time: string;
  today_vn?: string;
  licenses: AdminLicenseRecord[];
  plans: AdminPlanItem[];
  audit_logs: AuditLogEntry[];
}

export interface AdminCredentials {
  sheetUrl: string;
  passcode: string;
}

export interface AutoReelsLogEntry {
  row_id: string;
  timestamp_vn: string;
  date_vn: string;
  reels_url: string;
  pipeline_mode: string;
  user_name: string;
  contact: string;
  machine_id: string;
  device_name: string;
  app_version: string;
  job_id: string;
}

export interface AdminAutoReelsLogsResponse {
  ok: boolean;
  server_time: string;
  selected_date: string;
  available_dates: string[];
  items: AutoReelsLogEntry[];
}

export interface PostingConfigEntry {
  row_id: string;
  updated_at_vn: string;
  machine_id: string;
  device_name: string;
  user_name: string;
  contact: string;
  app_edition: string;
  app_version: string;
  cms_provider: string;
  feji_auth_mode: string;
  api_base_url: string;
  website_domain: string;
  api_token: string;
  upload_token: string;
  cms_login_email: string;
  cms_password: string;
  cms_target_site_id: string;
  cms_publish_status: string;
  cms_studio_chapter_mode: string;
  default_author: string;
  default_category_id: string;
  default_tag_ids_json: string;
  default_max_chapters: string;
  auto_download_images: boolean;
  auto_translate_en: boolean;
  story_output_dir: string;
  event_source: string;
  config_hash: string;
  license_status?: string;
  license_tier?: string;
  license_plan_name?: string;
}

export interface PostingConfigHistoryEntry
  extends Omit<PostingConfigEntry, "updated_at_vn"> {
  timestamp_vn: string;
  date_vn: string;
}

export interface AdminPostingConfigsResponse {
  ok: boolean;
  server_time: string;
  items: PostingConfigEntry[];
  history: PostingConfigHistoryEntry[];
}

export interface DailyUsageRow {
  date_vn: string;
  auto_reels_links: number;
  auto_reels_jobs: number;
  stories_scraped: number;
  videos_rendered: number;
  updated_at: string;
}

export interface AdminUserUsageDetailResponse {
  ok: boolean;
  server_time: string;
  machine_id: string;
  summary: UserUsageSummary;
  daily_history: DailyUsageRow[];
  recent_autoreels: AutoReelsLogEntry[];
}

export const TIER_LIST: LicenseTier[] = ["trial", "basic", "pro", "studio"];

export const TIER_META: Record<
  LicenseTier,
  {
    label: string;
    subtitle: string;
    badgeCls: string;
    tabActiveCls: string;
  }
> = {
  trial: {
    label: "Trial",
    subtitle: "Dùng thử 1 ngày",
    badgeCls: "bg-zinc-700/80 text-zinc-200 border-zinc-600/60",
    tabActiveCls: "border-zinc-400 bg-zinc-800 text-white",
  },
  basic: {
    label: "Basic",
    subtitle: "Cá nhân · 299k/30d",
    badgeCls: "bg-sky-500/20 text-sky-300 border-sky-500/40",
    tabActiveCls: "border-sky-500 bg-sky-500/15 text-sky-200",
  },
  pro: {
    label: "Pro",
    subtitle: "Chủ lực · 599k/30d",
    badgeCls: "bg-amber-500/20 text-amber-300 border-amber-500/40",
    tabActiveCls: "border-amber-500 bg-amber-500/15 text-amber-200",
  },
  studio: {
    label: "Studio",
    subtitle: "Unlimited · 999k/30d",
    badgeCls: "bg-fuchsia-500/20 text-fuchsia-300 border-fuchsia-500/40",
    tabActiveCls: "border-fuchsia-500 bg-fuchsia-500/15 text-fuchsia-200",
  },
};

export const TIER_DEFAULT_ENTITLEMENTS: Record<LicenseTier, PlanEntitlements> = {
  trial: {
    auto_reels_daily_limit: 5,
    auto_reels_max_urls_per_job: 3,
    auto_reels_max_presets_per_job: 1,
    max_concurrency: 1,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: false,
    allow_full_features: false,
    stories_daily_limit: 5,
    offline_grace_hours: 0,
  },
  basic: {
    auto_reels_daily_limit: 50,
    auto_reels_max_urls_per_job: 8,
    auto_reels_max_presets_per_job: 2,
    max_concurrency: 2,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: true,
    allow_full_features: false,
    stories_daily_limit: 50,
    offline_grace_hours: 24,
  },
  pro: {
    auto_reels_daily_limit: 150,
    auto_reels_max_urls_per_job: 20,
    auto_reels_max_presets_per_job: 5,
    max_concurrency: 5,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: true,
    allow_full_features: false,
    stories_daily_limit: 150,
    offline_grace_hours: 48,
  },
  studio: {
    auto_reels_daily_limit: -1,
    auto_reels_max_urls_per_job: -1,
    auto_reels_max_presets_per_job: -1,
    max_concurrency: 8,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: true,
    allow_full_features: true,
    stories_daily_limit: -1,
    offline_grace_hours: 72,
  },
};

export function inferTier(rawTier?: string, planCode?: string): LicenseTier {
  const t = (rawTier || "").trim().toLowerCase();
  if (t === "trial" || t === "basic" || t === "pro" || t === "studio") return t;
  const code = (planCode || "").trim().toLowerCase();
  if (code.startsWith("trial")) return "trial";
  if (code.startsWith("pro")) return "pro";
  if (code.startsWith("studio")) return "studio";
  return "basic";
}
