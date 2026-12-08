export type LicenseStatusCode =
  | "pending"
  | "active"
  | "expired"
  | "revoked"
  | "rejected"
  | "unlicensed";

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
}

export interface AdminPlanItem {
  plan_code: string;
  name: string;
  duration_days: number;
  price_label: string;
  description: string;
  is_active: boolean;
  sort_order: number;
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
