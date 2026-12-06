export type LicenseStatusCode =
  | "unlicensed"
  | "pending"
  | "active"
  | "expired"
  | "revoked"
  | "rejected";

export interface LicensePlan {
  plan_code: string;
  name: string;
  duration_days: number;
  price_label: string;
  description: string;
  is_active: boolean;
  sort_order: number;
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
  enforcement_enabled: boolean;
  sheet_configured: boolean;
  offline_grace_active: boolean;
  clock_tampered: boolean;
  days_remaining: number | null;
  plan_code: string | null;
  plan_name: string | null;
  plan_days: number | null;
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
