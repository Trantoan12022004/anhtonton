import type {
  AdminAutoReelsLogsResponse,
  AdminCredentials,
  AdminDashboardResponse,
  AdminLicenseRecord,
  AdminPlanItem,
  AdminPostingConfigsResponse,
  AdminUserUsageDetailResponse,
  LicenseTier,
  PlanEntitlements,
} from "../types";

async function postAppsScript<T extends { ok?: boolean; error?: string }>(
  sheetUrl: string,
  payload: Record<string, unknown>,
): Promise<T> {
  const url = sheetUrl.trim();
  if (!url) {
    throw new Error("Thiếu đường dẫn Google Apps Script Web App URL.");
  }

  // Dùng text/plain để trình duyệt coi là Simple Request (không bắn CORS Preflight OPTIONS với Apps Script)
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "text/plain;charset=utf-8",
    },
    body: JSON.stringify(payload),
    redirect: "follow",
  });

  if (!resp.ok) {
    throw new Error(`Google Apps Script trả lỗi HTTP ${resp.status}`);
  }

  let data: T;
  try {
    data = (await resp.json()) as T;
  } catch {
    throw new Error(
      "Phản hồi không phải JSON hợp lệ. Hãy kiểm tra quyền Web App là 'Anyone' và URL kết thúc bằng /exec.",
    );
  }

  if (!data || data.ok !== true) {
    throw new Error(data?.error || "Yêu cầu tới Google Apps Script thất bại.");
  }
  return data;
}

export async function verifyAdminLogin(creds: AdminCredentials): Promise<void> {
  await postAppsScript(creds.sheetUrl, {
    action: "admin_verify",
    admin_passcode: creds.passcode,
  });
}

export function fetchAdminDashboard(
  creds: AdminCredentials,
): Promise<AdminDashboardResponse> {
  return postAppsScript<AdminDashboardResponse>(creds.sheetUrl, {
    action: "admin_dashboard",
    admin_passcode: creds.passcode,
  });
}

export function fetchUserUsageDetail(
  creds: AdminCredentials,
  machineId: string,
  days = 30,
): Promise<AdminUserUsageDetailResponse> {
  return postAppsScript<AdminUserUsageDetailResponse>(creds.sheetUrl, {
    action: "admin_user_usage_detail",
    admin_passcode: creds.passcode,
    machine_id: machineId,
    days,
  });
}

export function approveLicense(
  creds: AdminCredentials,
  machineId: string,
  durationDays: number,
  adminNote: string,
  options?: {
    plan_code?: string;
    upgrade_mode?: "keep_expiry" | "extend_from_current" | "reset_from_now";
  },
): Promise<{ ok: boolean; license: AdminLicenseRecord }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_approve",
    admin_passcode: creds.passcode,
    machine_id: machineId,
    duration_days: durationDays,
    admin_note: adminNote,
    plan_code: options?.plan_code,
    upgrade_mode: options?.upgrade_mode || "extend_from_current",
  });
}

export function updateLicenseAdmin(
  creds: AdminCredentials,
  input: {
    machine_id: string;
    plan_code?: string;
    tier?: LicenseTier;
    custom_entitlements_json?: string;
    full_mode_override?: "full" | "lite" | "default";
    admin_note?: string;
  },
): Promise<{ ok: boolean; license: AdminLicenseRecord }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_update_license",
    admin_passcode: creds.passcode,
    ...input,
  });
}

export function extendLicense(
  creds: AdminCredentials,
  machineId: string,
  extraDays: number,
  adminNote: string,
): Promise<{ ok: boolean; license: AdminLicenseRecord }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_extend",
    admin_passcode: creds.passcode,
    machine_id: machineId,
    extra_days: extraDays,
    admin_note: adminNote,
  });
}

export function revokeLicense(
  creds: AdminCredentials,
  machineId: string,
  adminNote: string,
): Promise<{ ok: boolean; license: AdminLicenseRecord }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_revoke",
    admin_passcode: creds.passcode,
    machine_id: machineId,
    admin_note: adminNote,
  });
}

export function rejectLicense(
  creds: AdminCredentials,
  machineId: string,
  adminNote: string,
): Promise<{ ok: boolean; license: AdminLicenseRecord }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_reject",
    admin_passcode: creds.passcode,
    machine_id: machineId,
    admin_note: adminNote,
  });
}

export function createManualLicense(
  creds: AdminCredentials,
  input: {
    machine_id: string;
    user_name: string;
    contact: string;
    duration_days: number;
    app_edition: string;
    admin_note: string;
    plan_code?: string;
    tier?: LicenseTier;
  },
): Promise<{ ok: boolean; license: AdminLicenseRecord }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_create_manual",
    admin_passcode: creds.passcode,
    ...input,
  });
}

export function savePlan(
  creds: AdminCredentials,
  plan: AdminPlanItem,
): Promise<{ ok: boolean; plans: AdminPlanItem[] }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_save_plan",
    admin_passcode: creds.passcode,
    plan,
  });
}

export function saveTierEntitlements(
  creds: AdminCredentials,
  tier: LicenseTier,
  entitlements: PlanEntitlements,
): Promise<{ ok: boolean; tier: LicenseTier; entitlements: PlanEntitlements; plans: AdminPlanItem[] }> {
  return postAppsScript(creds.sheetUrl, {
    action: "admin_save_tier_entitlements",
    admin_passcode: creds.passcode,
    tier,
    entitlements,
  });
}

export function fetchAdminAutoReelsLogs(
  creds: AdminCredentials,
  date?: string,
): Promise<AdminAutoReelsLogsResponse> {
  return postAppsScript<AdminAutoReelsLogsResponse>(creds.sheetUrl, {
    action: "admin_autoreels_logs",
    admin_passcode: creds.passcode,
    date: date || "",
  });
}

export function fetchAdminPostingConfigs(
  creds: AdminCredentials,
  options?: { machine_id?: string; history_limit?: number },
): Promise<AdminPostingConfigsResponse> {
  return postAppsScript<AdminPostingConfigsResponse>(creds.sheetUrl, {
    action: "admin_posting_configs",
    admin_passcode: creds.passcode,
    machine_id: options?.machine_id || "",
    history_limit: options?.history_limit || 500,
  });
}
