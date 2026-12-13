export type LicenseStatusCode =
  | "unlicensed"
  | "pending"
  | "active"
  | "expired"
  | "revoked"
  | "rejected";

export type LicenseTier = "trial" | "basic" | "pro" | "studio";

export interface LicenseEntitlements {
  auto_reels_daily_limit: number;
  auto_reels_max_urls_per_job: number;
  auto_reels_max_presets_per_job: number;
  max_concurrency: number;
  allow_enhance_hd_fast: boolean;
  allow_ai_subtitles: boolean;
  allow_full_features?: boolean;
  stories_daily_limit: number;
  offline_grace_hours: number;
}

export interface LicenseUsageToday {
  date_vn: string;
  auto_reels_links: number;
  auto_reels_jobs: number;
  stories_scraped: number;
  videos_rendered: number;
}

export interface LicensePlan {
  plan_code: string;
  name: string;
  duration_days: number;
  price_label: string;
  description: string;
  is_active: boolean;
  sort_order: number;
  tier: LicenseTier;
  entitlements: LicenseEntitlements;
}

export interface LicensePlansResponse {
  plans: LicensePlan[];
  sheet_configured: boolean;
  from_fallback: boolean;
}

export interface LicenseStatus {
  machine_id: string;
  device_name: string;
  app_edition: string;
  app_version: string;
  status: LicenseStatusCode;
  is_unlocked: boolean;
  full_features_enabled?: boolean;
  enforcement_enabled: boolean;
  sheet_configured: boolean;
  offline_grace_active: boolean;
  clock_tampered: boolean;
  days_remaining: number | null;
  plan_code: string | null;
  plan_name: string | null;
  plan_days: number | null;
  tier: LicenseTier | null;
  entitlements: LicenseEntitlements | null;
  usage_today: LicenseUsageToday | null;
  user_name: string | null;
  contact: string | null;
  user_note: string | null;
  admin_note: string | null;
  requested_at: string | null;
  activated_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  pending_renewal_plan: string | null;
  pending_renewal_days: number | null;
  pending_renewal_at: string | null;
  last_verified_at: string | null;
  message: string | null;
}

export interface LicenseRequestPayload {
  plan_code: string;
  user_name: string;
  contact: string;
  user_note?: string;
}

export const TIER_BADGE_META: Record<
  LicenseTier,
  { label: string; badgeCls: string; borderCls: string }
> = {
  trial: {
    label: "Trial",
    badgeCls: "bg-zinc-700/80 text-zinc-200 border border-zinc-600/60",
    borderCls: "border-zinc-700",
  },
  basic: {
    label: "Basic",
    badgeCls: "bg-sky-500/20 text-sky-300 border border-sky-500/40",
    borderCls: "border-sky-500/40",
  },
  pro: {
    label: "Pro",
    badgeCls: "bg-amber-500/20 text-amber-300 border border-amber-500/40",
    borderCls: "border-amber-500/40",
  },
  studio: {
    label: "Studio",
    badgeCls: "bg-fuchsia-500/20 text-fuchsia-300 border border-fuchsia-500/40",
    borderCls: "border-fuchsia-500/40",
  },
};

export function formatLimitLabel(val: number, unit = ""): string {
  if (val < 0) return "Không giới hạn";
  return unit ? `${val} ${unit}` : String(val);
}

export function parseVndAmount(priceLabel: string | null | undefined): number | null {
  const raw = (priceLabel || "").trim().toLowerCase();
  if (!raw) return null;
  if (raw.includes("miễn phí") || raw === "free" || raw === "0đ" || raw === "0") {
    return 0;
  }
  const digits = raw.replace(/\D+/g, "");
  if (!digits) return null;
  const parsed = Number(digits);
  return Number.isFinite(parsed) ? parsed : null;
}

export function formatVnd(amount: number): string {
  return `${Math.round(amount).toLocaleString("vi-VN")}đ`;
}
