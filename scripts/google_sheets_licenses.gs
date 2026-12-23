/**
 * ============================================================================
 * AutoReel Studio Lite — Google Apps Script Quản Lý Bản Quyền Phân Tầng & Lưu Lượng
 * ============================================================================
 *
 * HƯỚNG DẪN CÀI ĐẶT / CẬP NHẬT NHANH:
 * 1. Mở Google Sheet quản lý bản quyền -> Tiện ích mở rộng (Extensions) -> Apps Script.
 * 2. Dán toàn bộ nội dung file này thay thế code cũ.
 * 3. Giữ nguyên hoặc đổi 2 hằng số bảo mật bên dưới:
 *      - ADMIN_PASSCODE: Mật khẩu đăng nhập vào Web Admin.
 *      - APP_SIGNING_SECRET: Chuỗi bí mật ký HMAC (khớp với LICENSE_SIGNING_SECRET trong app).
 * 4. Nhấn Lưu (Ctrl+S) -> Triển khai (Deploy) -> Quản lý các bản triển khai (Manage deployments) ->
 *    Chọn biểu tượng Chỉnh sửa (bút chì) -> Phiên bản mới (New version) -> Triển khai (Deploy).
 *
 * GHI CHÚ NÂNG CẤP TỪ BẢN CŨ:
 * - Script tự động bổ sung các cột mới ("tier", "entitlements_json", "custom_entitlements_json"),
 *   tự động khởi tạo 7 gói mẫu (Trial 1d, Basic 30d/90d, Pro 30d/90d, Studio 30d/90d),
 *   tạo tab "UsageDaily" thống kê lưu lượng theo ngày VN, và tự chuyển khách cũ "plan_30d" -> "basic_30d"
 *   mà vẫn giữ nguyên ngày kích hoạt & ngày hết hạn cũ.
 */

// ====== CẤU HÌNH BẢO MẬT (BẮT BUỘC ĐỔI TRƯỚC KHI DEPLOY) ======
const ADMIN_PASSCODE = "DOI-MAT-KHAU-ADMIN-TAI-DAY";
const APP_SIGNING_SECRET = "DOI-CHUOI-KY-HMAC-TAI-DAY";

const LICENSES_SHEET = "Licenses";
const PLANS_SHEET = "Plans";
const AUDIT_SHEET = "AuditLogs";
const USAGE_DAILY_SHEET = "UsageDaily";
const AUTOREELS_ALL_SHEET = "AutoReels_All";
const POSTING_CONFIGS_SHEET = "PostingConfigs";
const POSTING_CONFIG_HISTORY_SHEET = "PostingConfigHistory";
const VN_TIMEZONE = "Asia/Ho_Chi_Minh";

const LICENSE_HEADERS = [
  "request_id",
  "machine_id",
  "device_name",
  "user_name",
  "contact",
  "app_edition",
  "app_version",
  "plan_code",
  "plan_name",
  "plan_days",
  "status",
  "requested_at",
  "activated_at",
  "expires_at",
  "revoked_at",
  "last_seen_at",
  "user_note",
  "admin_note",
  "pending_renewal_plan",
  "pending_renewal_days",
  "pending_renewal_at",
  "tier",
  "custom_entitlements_json",
];

const PLAN_HEADERS = [
  "plan_code",
  "name",
  "duration_days",
  "price_label",
  "description",
  "is_active",
  "sort_order",
  "tier",
  "entitlements_json",
];

const AUDIT_HEADERS = [
  "timestamp",
  "actor",
  "action",
  "machine_id",
  "detail",
];

const USAGE_DAILY_HEADERS = [
  "date_vn",
  "machine_id",
  "auto_reels_links",
  "auto_reels_jobs",
  "stories_scraped",
  "videos_rendered",
  "updated_at",
];

const AUTOREELS_HEADERS = [
  "timestamp_vn",
  "date_vn",
  "reels_url",
  "pipeline_mode",
  "user_name",
  "contact",
  "machine_id",
  "device_name",
  "app_version",
  "job_id",
];

const POSTING_CONFIG_HEADERS = [
  "updated_at_vn",
  "machine_id",
  "device_name",
  "user_name",
  "contact",
  "app_edition",
  "app_version",
  "cms_provider",
  "feji_auth_mode",
  "api_base_url",
  "website_domain",
  "api_token",
  "upload_token",
  "cms_login_email",
  "cms_password",
  "cms_target_site_id",
  "cms_publish_status",
  "cms_studio_chapter_mode",
  "default_author",
  "default_category_id",
  "default_tag_ids_json",
  "default_max_chapters",
  "auto_download_images",
  "auto_translate_en",
  "story_output_dir",
  "event_source",
  "config_hash",
];

const POSTING_CONFIG_HISTORY_HEADERS = [
  "timestamp_vn",
  "date_vn",
  "machine_id",
  "device_name",
  "user_name",
  "contact",
  "app_edition",
  "app_version",
  "cms_provider",
  "feji_auth_mode",
  "api_base_url",
  "website_domain",
  "api_token",
  "upload_token",
  "cms_login_email",
  "cms_password",
  "cms_target_site_id",
  "cms_publish_status",
  "cms_studio_chapter_mode",
  "default_author",
  "default_category_id",
  "default_tag_ids_json",
  "default_max_chapters",
  "auto_download_images",
  "auto_translate_en",
  "story_output_dir",
  "event_source",
  "config_hash",
];

const ENTITLEMENT_SORTED_KEYS = [
  "allow_ai_subtitles",
  "allow_enhance_hd_fast",
  "allow_full_features",
  "auto_reels_daily_limit",
  "auto_reels_max_presets_per_job",
  "auto_reels_max_urls_per_job",
  "max_concurrency",
  "offline_grace_hours",
  "stories_daily_limit",
];

const DEFAULT_TIER_ENTITLEMENTS = {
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

function normalizeTier_(rawTier, planCode) {
  const t = String(rawTier || "").trim().toLowerCase();
  if (t === "trial" || t === "basic" || t === "pro" || t === "studio") {
    return t;
  }
  const code = String(planCode || "").trim().toLowerCase();
  if (code.indexOf("trial") === 0) return "trial";
  if (code.indexOf("pro") === 0) return "pro";
  if (code.indexOf("studio") === 0) return "studio";
  return "basic";
}

function toIntWithUnlimited_(val, fallbackVal, minPositive) {
  if (val === undefined || val === null || val === "") return fallbackVal;
  const n = Number(val);
  if (isNaN(n)) return fallbackVal;
  const rounded = Math.trunc(n);
  if (rounded < 0) return -1;
  return Math.max(minPositive || 0, rounded);
}

function canonicalizeEntitlements_(tier, rawInput) {
  const normTier = normalizeTier_(tier, "");
  const base = DEFAULT_TIER_ENTITLEMENTS[normTier] || DEFAULT_TIER_ENTITLEMENTS.basic;
  let parsed = {};
  if (typeof rawInput === "string") {
    const trimmed = rawInput.trim();
    if (trimmed) {
      try {
        const obj = JSON.parse(trimmed);
        if (obj && typeof obj === "object" && !Array.isArray(obj)) {
          parsed = obj;
        }
      } catch (_err) {
        parsed = {};
      }
    }
  } else if (rawInput && typeof rawInput === "object" && !Array.isArray(rawInput)) {
    parsed = rawInput;
  }

  const normalized = {
    allow_ai_subtitles:
      parsed.allow_ai_subtitles !== undefined
        ? toBool_(parsed.allow_ai_subtitles)
        : Boolean(base.allow_ai_subtitles),
    allow_enhance_hd_fast:
      parsed.allow_enhance_hd_fast !== undefined
        ? toBool_(parsed.allow_enhance_hd_fast)
        : Boolean(base.allow_enhance_hd_fast),
    // Strict rule: Full mode is ONLY available on Studio tier; lower tiers are always locked to Lite.
    allow_full_features:
      normTier === "studio"
        ? parsed.allow_full_features !== undefined
          ? toBool_(parsed.allow_full_features)
          : Boolean(base.allow_full_features)
        : false,
    auto_reels_daily_limit: toIntWithUnlimited_(
      parsed.auto_reels_daily_limit,
      base.auto_reels_daily_limit,
      0
    ),
    auto_reels_max_presets_per_job: toIntWithUnlimited_(
      parsed.auto_reels_max_presets_per_job,
      base.auto_reels_max_presets_per_job,
      1
    ),
    auto_reels_max_urls_per_job: toIntWithUnlimited_(
      parsed.auto_reels_max_urls_per_job,
      base.auto_reels_max_urls_per_job,
      1
    ),
    max_concurrency: Math.max(
      1,
      Math.min(8, Number(parsed.max_concurrency !== undefined ? parsed.max_concurrency : base.max_concurrency) || base.max_concurrency)
    ),
    offline_grace_hours: Math.max(
      0,
      Number(parsed.offline_grace_hours !== undefined ? parsed.offline_grace_hours : base.offline_grace_hours) || 0
    ),
    stories_daily_limit: toIntWithUnlimited_(
      parsed.stories_daily_limit,
      base.stories_daily_limit,
      0
    ),
  };

  const ordered = {};
  for (let i = 0; i < ENTITLEMENT_SORTED_KEYS.length; i++) {
    const k = ENTITLEMENT_SORTED_KEYS[i];
    ordered[k] = normalized[k];
  }
  return {
    tier: normTier,
    entitlements: ordered,
    entitlements_json: JSON.stringify(ordered),
  };
}

const DEFAULT_PLANS = [
  [
    "trial_1d",
    "Dùng thử (Trial)",
    1,
    "Miễn phí",
    "Trải nghiệm nhanh Auto Reels trong 24h",
    true,
    1,
    "trial",
    canonicalizeEntitlements_("trial", DEFAULT_TIER_ENTITLEMENTS.trial).entitlements_json,
  ],
  [
    "basic_30d",
    "Basic · 1 Tháng",
    30,
    "299.000đ",
    "Phù hợp cá nhân (50 link/ngày, 2 luồng)",
    true,
    2,
    "basic",
    canonicalizeEntitlements_("basic", DEFAULT_TIER_ENTITLEMENTS.basic).entitlements_json,
  ],
  [
    "basic_90d",
    "Basic · 3 Tháng",
    90,
    "687.000đ",
    "Tiết kiệm 210.000đ (~229k/tháng)",
    true,
    3,
    "basic",
    canonicalizeEntitlements_("basic", DEFAULT_TIER_ENTITLEMENTS.basic).entitlements_json,
  ],
  [
    "basic_180d",
    "Basic · 6 Tháng",
    180,
    "1.134.000đ",
    "Tiết kiệm 660.000đ (~189k/tháng)",
    true,
    4,
    "basic",
    canonicalizeEntitlements_("basic", DEFAULT_TIER_ENTITLEMENTS.basic).entitlements_json,
  ],
  [
    "pro_30d",
    "Pro · 1 Tháng",
    30,
    "599.000đ",
    "Gói chủ lực (150 link/ngày, 5 luồng)",
    true,
    5,
    "pro",
    canonicalizeEntitlements_("pro", DEFAULT_TIER_ENTITLEMENTS.pro).entitlements_json,
  ],
  [
    "pro_90d",
    "Pro · 3 Tháng",
    90,
    "1.347.000đ",
    "Tiết kiệm 450.000đ (~449k/tháng)",
    true,
    6,
    "pro",
    canonicalizeEntitlements_("pro", DEFAULT_TIER_ENTITLEMENTS.pro).entitlements_json,
  ],
  [
    "pro_180d",
    "Pro · 6 Tháng",
    180,
    "2.154.000đ",
    "Tiết kiệm 1.440.000đ (~359k/tháng)",
    true,
    7,
    "pro",
    canonicalizeEntitlements_("pro", DEFAULT_TIER_ENTITLEMENTS.pro).entitlements_json,
  ],
  [
    "studio_30d",
    "Studio · 1 Tháng",
    30,
    "999.000đ",
    "Không giới hạn, tối đa 8 luồng song song",
    true,
    8,
    "studio",
    canonicalizeEntitlements_("studio", DEFAULT_TIER_ENTITLEMENTS.studio).entitlements_json,
  ],
  [
    "studio_90d",
    "Studio · 3 Tháng",
    90,
    "2.247.000đ",
    "Tiết kiệm 750.000đ (~749k/tháng)",
    true,
    9,
    "studio",
    canonicalizeEntitlements_("studio", DEFAULT_TIER_ENTITLEMENTS.studio).entitlements_json,
  ],
  [
    "studio_180d",
    "Studio · 6 Tháng",
    180,
    "3.594.000đ",
    "Tiết kiệm 2.400.000đ (~599k/tháng)",
    true,
    10,
    "studio",
    canonicalizeEntitlements_("studio", DEFAULT_TIER_ENTITLEMENTS.studio).entitlements_json,
  ],
];

function jsonOut_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}

function nowIso_() {
  return new Date().toISOString();
}

function addDaysIso_(baseDate, days) {
  const ms = baseDate.getTime() + Number(days) * 24 * 60 * 60 * 1000;
  return new Date(ms).toISOString();
}

function parseIsoDate_(val) {
  if (!val) return null;
  if (val instanceof Date) {
    return isNaN(val.getTime()) ? null : val;
  }
  const s = String(val).trim();
  if (!s) return null;
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}

function toIsoStr_(val) {
  if (!val) return "";
  if (val instanceof Date) {
    return isNaN(val.getTime()) ? "" : val.toISOString();
  }
  return String(val).trim();
}

function toBool_(val) {
  if (val === true) return true;
  if (val === false) return false;
  const s = String(val || "").trim().toLowerCase();
  return s === "true" || s === "1" || s === "yes";
}

function hmacSha256Hex_(secret, message) {
  if (!secret) return "";
  const raw = Utilities.computeHmacSha256Signature(
    Utilities.newBlob(message).getBytes(),
    Utilities.newBlob(secret).getBytes()
  );
  return raw
    .map((b) => ("0" + ((b + 256) % 256).toString(16)).slice(-2))
    .join("");
}

function signLicenseStatus_(licObj, serverTime, effectiveTier, entitlementsCanonical) {
  if (!APP_SIGNING_SECRET) return "";
  const canonical = [
    String(licObj.machine_id || "").trim(),
    String(licObj.status || "").trim(),
    String(licObj.plan_code || "").trim(),
    String(effectiveTier || "").trim(),
    String(entitlementsCanonical || "").trim(),
    String(licObj.activated_at || "").trim(),
    String(licObj.expires_at || "").trim(),
    String(licObj.revoked_at || "").trim(),
    String(serverTime || "").trim(),
  ].join("|");
  return hmacSha256Hex_(APP_SIGNING_SECRET, canonical);
}

function signAutoReelsLog_(machineId, jobId, pipelineMode, reelsUrls) {
  if (!APP_SIGNING_SECRET) return "";
  const firstUrl = reelsUrls.length > 0 ? String(reelsUrls[0] || "").trim() : "";
  const canonical = [
    String(machineId || "").trim().toUpperCase(),
    String(jobId || "").trim(),
    String(pipelineMode || "").trim(),
    String(reelsUrls.length),
    firstUrl,
  ].join("|");
  return hmacSha256Hex_(APP_SIGNING_SECRET, canonical);
}

function signUsageReport_(machineId, dateVn, deltaLinks, deltaJobs, deltaStories, deltaRendered) {
  if (!APP_SIGNING_SECRET) return "";
  const canonical = [
    String(machineId || "").trim().toUpperCase(),
    String(dateVn || "").trim(),
    String(Math.max(0, Number(deltaLinks) || 0)),
    String(Math.max(0, Number(deltaJobs) || 0)),
    String(Math.max(0, Number(deltaStories) || 0)),
    String(Math.max(0, Number(deltaRendered) || 0)),
  ].join("|");
  return hmacSha256Hex_(APP_SIGNING_SECRET, canonical);
}

function signPostingConfigSync_(machineId, cmsProvider, apiBaseUrl, websiteDomain, configHash, eventSource) {
  if (!APP_SIGNING_SECRET) return "";
  const canonical = [
    String(machineId || "").trim().toUpperCase(),
    String(cmsProvider || "").trim(),
    String(apiBaseUrl || "").trim(),
    String(websiteDomain || "").trim(),
    String(configHash || "").trim(),
    String(eventSource || "").trim(),
  ].join("|");
  return hmacSha256Hex_(APP_SIGNING_SECRET, canonical);
}

function formatVnDate_(d) {
  return Utilities.formatDate(d, VN_TIMEZONE, "yyyy-MM-dd");
}

function formatVnDateTime_(d) {
  return Utilities.formatDate(d, VN_TIMEZONE, "yyyy-MM-dd HH:mm:ss");
}

function parseVnDateCell_(val) {
  if (!val) return "";
  if (val instanceof Date) {
    return isNaN(val.getTime()) ? "" : formatVnDate_(val);
  }
  const s = String(val).trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  const parsed = new Date(s);
  if (!isNaN(parsed.getTime())) return formatVnDate_(parsed);
  return s;
}

function appendRowsBatch_(sheet, rows) {
  if (!rows || rows.length === 0) return;
  const startRow = sheet.getLastRow() + 1;
  sheet.getRange(startRow, 1, rows.length, rows[0].length).setValues(rows);
}

function listAvailableAutoReelsDates_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheets = ss.getSheets();
  const dates = [];
  for (let i = 0; i < sheets.length; i++) {
    const name = String(sheets[i].getName() || "").trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(name)) {
      dates.push(name);
    }
  }
  dates.sort((a, b) => (a < b ? 1 : a > b ? -1 : 0));
  return dates;
}

function readAutoReelsSheetRows_(sheet, sheetKey, maxRows, machineIdFilter) {
  if (!sheet) return [];
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const limit = Math.max(1, Number(maxRows) || 1000);
  const scanRows = machineIdFilter ? Math.min(lastRow - 1, 3000) : Math.min(lastRow - 1, limit);
  const startRow = Math.max(2, lastRow - scanRows + 1);
  const numRows = lastRow - startRow + 1;
  const values = sheet
    .getRange(startRow, 1, numRows, AUTOREELS_HEADERS.length)
    .getDisplayValues();
  const targetMid = machineIdFilter ? String(machineIdFilter).trim().toUpperCase() : "";
  const items = [];
  for (let i = values.length - 1; i >= 0; i--) {
    const r = values[i];
    const url = String(r[2] || "").trim();
    if (!url) continue;
    const mid = String(r[6] || "").trim().toUpperCase();
    if (targetMid && mid !== targetMid) continue;
    items.push({
      row_id: sheetKey + "-" + String(startRow + i),
      timestamp_vn: String(r[0] || "").trim(),
      date_vn: String(r[1] || "").trim(),
      reels_url: url,
      pipeline_mode: String(r[3] || "full_auto").trim(),
      user_name: String(r[4] || "").trim(),
      contact: String(r[5] || "").trim(),
      machine_id: mid,
      device_name: String(r[7] || "").trim(),
      app_version: String(r[8] || "").trim(),
      job_id: String(r[9] || "").trim(),
    });
    if (items.length >= limit) break;
  }
  return items;
}

function verifyAdminPasscode_(provided) {
  const configured = String(ADMIN_PASSCODE || "").trim();
  if (!configured) return false;
  return String(provided || "").trim() === configured;
}

function ensureSheetHeaders_(sheet, headers) {
  const lastCol = sheet.getLastColumn();
  if (lastCol < headers.length) {
    const startCol = Math.max(1, lastCol + 1);
    const missing = headers.slice(startCol - 1);
    if (missing.length > 0) {
      const range = sheet.getRange(1, startCol, 1, missing.length);
      range.setValues([missing]);
      range.setFontWeight("bold");
      range.setBackground("#18181b");
      range.setFontColor("#f4f4f5");
    }
  }
}

function ensureSheet_(name, headers, seedRows) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(name);
  if (!sheet) {
    sheet = ss.insertSheet(name);
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(headers);
    const headerRange = sheet.getRange(1, 1, 1, headers.length);
    headerRange.setFontWeight("bold");
    headerRange.setBackground("#18181b");
    headerRange.setFontColor("#f4f4f5");
    sheet.setFrozenRows(1);

    if (seedRows && seedRows.length > 0) {
      sheet.getRange(2, 1, seedRows.length, headers.length).setValues(seedRows);
    }
  } else {
    ensureSheetHeaders_(sheet, headers);
  }
  return sheet;
}

function getLicensesSheet_() {
  return ensureSheet_(LICENSES_SHEET, LICENSE_HEADERS, null);
}

function getPlansSheet_() {
  const sheet = ensureSheet_(PLANS_SHEET, PLAN_HEADERS, DEFAULT_PLANS);
  const lastRow = sheet.getLastRow();
  if (lastRow > 1) {
    const values = sheet.getRange(2, 1, lastRow - 1, PLAN_HEADERS.length).getValues();
    let hasTieredPlan = false;
    let legacyRowIdx = -1;
    for (let i = 0; i < values.length; i++) {
      const code = String(values[i][0] || "").trim().toLowerCase();
      if (
        code === "trial_1d" ||
        code === "basic_30d" ||
        code === "pro_30d" ||
        code === "studio_30d"
      ) {
        hasTieredPlan = true;
      }
      if (code === "plan_30d") {
        legacyRowIdx = i;
      }
    }
    const existingCodes = {};
    for (let i = 0; i < values.length; i++) {
      existingCodes[String(values[i][0] || "").trim()] = true;
    }
    if (!hasTieredPlan) {
      if (legacyRowIdx >= 0) {
        // Deactivate legacy plan_30d in favor of basic_30d
        sheet.getRange(legacyRowIdx + 2, 6).setValue(false);
        sheet.getRange(legacyRowIdx + 2, 8).setValue("basic");
        sheet
          .getRange(legacyRowIdx + 2, 9)
          .setValue(canonicalizeEntitlements_("basic", DEFAULT_TIER_ENTITLEMENTS.basic).entitlements_json);
      }
      const toAppend = DEFAULT_PLANS.filter((row) => !existingCodes[row[0]]);
      if (toAppend.length > 0) {
        appendRowsBatch_(sheet, toAppend);
      }
    } else {
      // Auto-seed any newly added 6-month (180d) default plans if missing from existing tiered Plans sheet
      const toAppend180 = DEFAULT_PLANS.filter(
        (row) => row[0].indexOf("_180d") > 0 && !existingCodes[row[0]]
      );
      if (toAppend180.length > 0) {
        appendRowsBatch_(sheet, toAppend180);
      }
    }
  }
  return sheet;
}

function getAuditSheet_() {
  return ensureSheet_(AUDIT_SHEET, AUDIT_HEADERS, null);
}

function getUsageDailySheet_() {
  return ensureSheet_(USAGE_DAILY_SHEET, USAGE_DAILY_HEADERS, null);
}

function getPostingConfigsSheet_() {
  return ensureSheet_(POSTING_CONFIGS_SHEET, POSTING_CONFIG_HEADERS, null);
}

function getPostingConfigHistorySheet_() {
  return ensureSheet_(POSTING_CONFIG_HISTORY_SHEET, POSTING_CONFIG_HISTORY_HEADERS, null);
}

function writePlainTextRow_(sheet, rowNum, rowValues) {
  const range = sheet.getRange(rowNum, 1, 1, rowValues.length);
  range.setNumberFormat("@");
  range.setValues([rowValues.map((v) => (v === undefined || v === null ? "" : String(v)))]);
}

function appendPlainTextRow_(sheet, rowValues) {
  const nextRow = sheet.getLastRow() + 1;
  writePlainTextRow_(sheet, nextRow, rowValues);
}

function postingConfigRowToObj_(row, isHistory, rowId) {
  const headers = isHistory ? POSTING_CONFIG_HISTORY_HEADERS : POSTING_CONFIG_HEADERS;
  const obj = { row_id: rowId };
  for (let i = 0; i < headers.length; i++) {
    const key = headers[i];
    const val = row[i] !== undefined && row[i] !== null ? String(row[i]) : "";
    if (key === "auto_download_images" || key === "auto_translate_en") {
      obj[key] = toBool_(val);
    } else if (key === "machine_id") {
      obj[key] = val.trim().toUpperCase();
    } else {
      obj[key] = val.trim();
    }
  }
  return obj;
}

function buildLicenseLookupByMachine_() {
  const map = {};
  try {
    const sheet = getLicensesSheet_();
    const lastRow = sheet.getLastRow();
    if (lastRow <= 1) return map;
    const values = sheet.getRange(2, 1, lastRow - 1, LICENSE_HEADERS.length).getValues();
    for (let i = 0; i < values.length; i++) {
      const lic = rowToLicense_(values[i]);
      const mid = String(lic.machine_id || "").trim().toUpperCase();
      if (!mid) continue;
      map[mid] = {
        user_name: lic.user_name || "",
        contact: lic.contact || "",
        device_name: lic.device_name || "",
        status: lic.status || "",
        tier: normalizeTier_(lic.tier, lic.plan_code),
        plan_name: lic.plan_name || lic.plan_code || "",
      };
    }
  } catch (_err) {
    // Non-fatal lookup
  }
  return map;
}

function listPostingConfigs_(licenseMap) {
  const sheet = getPostingConfigsSheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const values = sheet
    .getRange(2, 1, lastRow - 1, POSTING_CONFIG_HEADERS.length)
    .getDisplayValues();
  const items = [];
  for (let i = 0; i < values.length; i++) {
    const mid = String(values[i][1] || "").trim().toUpperCase();
    if (!mid) continue;
    const obj = postingConfigRowToObj_(values[i], false, "cfg-" + String(i + 2));
    const licInfo = licenseMap && licenseMap[mid];
    if (licInfo) {
      if (!obj.user_name && licInfo.user_name) obj.user_name = licInfo.user_name;
      if (!obj.contact && licInfo.contact) obj.contact = licInfo.contact;
      if (!obj.device_name && licInfo.device_name) obj.device_name = licInfo.device_name;
      obj.license_status = licInfo.status;
      obj.license_tier = licInfo.tier;
      obj.license_plan_name = licInfo.plan_name;
    }
    items.push(obj);
  }
  items.sort((a, b) => (a.updated_at_vn < b.updated_at_vn ? 1 : a.updated_at_vn > b.updated_at_vn ? -1 : 0));
  return items;
}

function listPostingConfigHistory_(licenseMap, maxRows, machineIdFilter) {
  const sheet = getPostingConfigHistorySheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const limit = Math.max(1, Math.min(2000, Number(maxRows) || 500));
  const targetMid = machineIdFilter ? String(machineIdFilter).trim().toUpperCase() : "";
  const scanRows = targetMid ? Math.min(lastRow - 1, 3000) : Math.min(lastRow - 1, limit);
  const startRow = Math.max(2, lastRow - scanRows + 1);
  const numRows = lastRow - startRow + 1;
  const values = sheet
    .getRange(startRow, 1, numRows, POSTING_CONFIG_HISTORY_HEADERS.length)
    .getDisplayValues();
  const items = [];
  for (let i = values.length - 1; i >= 0; i--) {
    const mid = String(values[i][2] || "").trim().toUpperCase();
    if (!mid) continue;
    if (targetMid && mid !== targetMid) continue;
    const obj = postingConfigRowToObj_(values[i], true, "hist-" + String(startRow + i));
    const licInfo = licenseMap && licenseMap[mid];
    if (licInfo) {
      if (!obj.user_name && licInfo.user_name) obj.user_name = licInfo.user_name;
      if (!obj.contact && licInfo.contact) obj.contact = licInfo.contact;
      if (!obj.device_name && licInfo.device_name) obj.device_name = licInfo.device_name;
    }
    items.push(obj);
    if (items.length >= limit) break;
  }
  return items;
}

function appendAudit_(actor, action, machineId, detail) {
  try {
    const sheet = getAuditSheet_();
    sheet.appendRow([
      nowIso_(),
      String(actor || "system"),
      String(action || ""),
      String(machineId || ""),
      String(detail || ""),
    ]);
  } catch (_err) {
    // Non-fatal audit write
  }
}

function rowToPlan_(row) {
  const planCode = String(row[0] || "").trim();
  const tier = normalizeTier_(row[7], planCode);
  const canon = canonicalizeEntitlements_(tier, row[8]);
  return {
    plan_code: planCode,
    name: String(row[1] || "").trim(),
    duration_days: Number(row[2]) || 30,
    price_label: String(row[3] || "").trim(),
    description: String(row[4] || "").trim(),
    is_active: toBool_(row[5]),
    sort_order: Number(row[6]) || 1,
    tier: canon.tier,
    entitlements: canon.entitlements,
    entitlements_json: canon.entitlements_json,
  };
}

function listAllPlans_() {
  const sheet = getPlansSheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) {
    return DEFAULT_PLANS.map(rowToPlan_);
  }
  const values = sheet.getRange(2, 1, lastRow - 1, PLAN_HEADERS.length).getValues();
  return values
    .filter((r) => String(r[0] || "").trim() !== "")
    .map(rowToPlan_)
    .sort((a, b) => a.sort_order - b.sort_order);
}

function rowToLicense_(row) {
  const obj = {};
  for (let i = 0; i < LICENSE_HEADERS.length; i++) {
    const key = LICENSE_HEADERS[i];
    const val = row[i] !== undefined ? row[i] : "";
    if (
      key === "requested_at" ||
      key === "activated_at" ||
      key === "expires_at" ||
      key === "revoked_at" ||
      key === "last_seen_at" ||
      key === "pending_renewal_at"
    ) {
      obj[key] = toIsoStr_(val);
    } else if (key === "plan_days" || key === "pending_renewal_days") {
      obj[key] = val === "" || val === null ? 0 : Number(val) || 0;
    } else {
      obj[key] = String(val || "").trim();
    }
  }
  return obj;
}

function licenseToRow_(obj) {
  return LICENSE_HEADERS.map((key) => {
    const v = obj[key];
    return v !== undefined && v !== null ? v : "";
  });
}

function migrateLegacyLicense_(lic) {
  let changed = false;
  const code = String(lic.plan_code || "").trim().toLowerCase();
  if (code === "plan_30d") {
    lic.plan_code = "basic_30d";
    if (!lic.plan_name || lic.plan_name === "Gói 30 ngày") {
      lic.plan_name = "Basic · 1 Tháng";
    }
    lic.tier = "basic";
    changed = true;
  } else if (!lic.tier && (code || lic.status === "active" || lic.status === "expired" || lic.status === "pending")) {
    lic.tier = normalizeTier_("", code);
    changed = true;
  }
  if (String(lic.pending_renewal_plan || "").trim().toLowerCase() === "plan_30d") {
    lic.pending_renewal_plan = "basic_30d";
    changed = true;
  }
  return changed;
}

function resolveEffectiveEntitlements_(lic, plans) {
  const tier = normalizeTier_(lic.tier, lic.plan_code);
  let baseObj = DEFAULT_TIER_ENTITLEMENTS[tier] || DEFAULT_TIER_ENTITLEMENTS.basic;
  const matchedPlan = (plans || []).find((p) => p.plan_code === lic.plan_code);
  if (matchedPlan && matchedPlan.entitlements) {
    baseObj = matchedPlan.entitlements;
  }

  let merged = Object.assign({}, baseObj);
  if (lic.custom_entitlements_json) {
    try {
      const custom = JSON.parse(String(lic.custom_entitlements_json));
      if (custom && typeof custom === "object" && !Array.isArray(custom)) {
        merged = Object.assign(merged, custom);
      }
    } catch (_err) {
      // Ignore corrupt custom JSON
    }
  }
  return canonicalizeEntitlements_(tier, merged);
}

function findLicenseByMachineId_(sheet, machineId) {
  const target = String(machineId || "").trim().toUpperCase();
  const lastRow = sheet.getLastRow();
  if (!target || lastRow <= 1) return null;
  const values = sheet.getRange(2, 1, lastRow - 1, LICENSE_HEADERS.length).getValues();
  for (let i = values.length - 1; i >= 0; i--) {
    const mid = String(values[i][1] || "").trim().toUpperCase();
    if (mid === target) {
      return { rowNum: i + 2, data: rowToLicense_(values[i]) };
    }
  }
  return null;
}

function normalizeExpiry_(lic, now) {
  if (lic.status === "active") {
    const exp = parseIsoDate_(lic.expires_at);
    if (!exp || exp.getTime() <= now.getTime()) {
      lic.status = "expired";
      return true;
    }
  }
  return false;
}

function upsertUsageDaily_(machineId, dateVn, deltaLinks, deltaJobs, deltaStories, deltaRendered) {
  const mid = String(machineId || "").trim().toUpperCase();
  const day = String(dateVn || "").trim() || formatVnDate_(new Date());
  const dLinks = Math.max(0, Math.trunc(Number(deltaLinks) || 0));
  const dJobs = Math.max(0, Math.trunc(Number(deltaJobs) || 0));
  const dStories = Math.max(0, Math.trunc(Number(deltaStories) || 0));
  const dRendered = Math.max(0, Math.trunc(Number(deltaRendered) || 0));

  const sheet = getUsageDailySheet_();
  const lastRow = sheet.getLastRow();
  const nowStr = nowIso_();

  if (lastRow > 1) {
    const values = sheet.getRange(2, 1, lastRow - 1, USAGE_DAILY_HEADERS.length).getValues();
    for (let i = values.length - 1; i >= 0; i--) {
      const rDate = parseVnDateCell_(values[i][0]);
      const rMid = String(values[i][1] || "").trim().toUpperCase();
      if (rDate === day && rMid === mid) {
        const nextLinks = (Number(values[i][2]) || 0) + dLinks;
        const nextJobs = (Number(values[i][3]) || 0) + dJobs;
        const nextStories = (Number(values[i][4]) || 0) + dStories;
        const nextRendered = (Number(values[i][5]) || 0) + dRendered;
        sheet
          .getRange(i + 2, 1, 1, USAGE_DAILY_HEADERS.length)
          .setValues([[day, mid, nextLinks, nextJobs, nextStories, nextRendered, nowStr]]);
        return {
          date_vn: day,
          auto_reels_links: nextLinks,
          auto_reels_jobs: nextJobs,
          stories_scraped: nextStories,
          videos_rendered: nextRendered,
        };
      }
    }
  }

  sheet.appendRow([day, mid, dLinks, dJobs, dStories, dRendered, nowStr]);
  return {
    date_vn: day,
    auto_reels_links: dLinks,
    auto_reels_jobs: dJobs,
    stories_scraped: dStories,
    videos_rendered: dRendered,
  };
}

function getMachineTodayUsage_(machineId, dateVn) {
  const mid = String(machineId || "").trim().toUpperCase();
  const day = String(dateVn || "").trim() || formatVnDate_(new Date());
  const empty = {
    date_vn: day,
    auto_reels_links: 0,
    auto_reels_jobs: 0,
    stories_scraped: 0,
    videos_rendered: 0,
  };
  if (!mid) return empty;

  const sheet = getUsageDailySheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return empty;
  const values = sheet.getRange(2, 1, lastRow - 1, USAGE_DAILY_HEADERS.length).getValues();
  for (let i = values.length - 1; i >= 0; i--) {
    const rDate = parseVnDateCell_(values[i][0]);
    const rMid = String(values[i][1] || "").trim().toUpperCase();
    if (rDate === day && rMid === mid) {
      return {
        date_vn: day,
        auto_reels_links: Number(values[i][2]) || 0,
        auto_reels_jobs: Number(values[i][3]) || 0,
        stories_scraped: Number(values[i][4]) || 0,
        videos_rendered: Number(values[i][5]) || 0,
      };
    }
  }
  return empty;
}

function emptyUsageWindow_() {
  return {
    auto_reels_links: 0,
    auto_reels_jobs: 0,
    stories_scraped: 0,
    videos_rendered: 0,
  };
}

function addUsageToWindow_(win, links, jobs, stories, rendered) {
  win.auto_reels_links += links;
  win.auto_reels_jobs += jobs;
  win.stories_scraped += stories;
  win.videos_rendered += rendered;
}

function buildUsageSummariesByMachine_() {
  const now = new Date();
  const todayVn = formatVnDate_(now);
  const cut7 = formatVnDate_(new Date(now.getTime() - 6 * 24 * 60 * 60 * 1000));
  const cut30 = formatVnDate_(new Date(now.getTime() - 29 * 24 * 60 * 60 * 1000));

  const sheet = getUsageDailySheet_();
  const lastRow = sheet.getLastRow();
  const map = {};
  if (lastRow <= 1) return map;

  const values = sheet.getRange(2, 1, lastRow - 1, USAGE_DAILY_HEADERS.length).getValues();
  for (let i = 0; i < values.length; i++) {
    const day = parseVnDateCell_(values[i][0]);
    const mid = String(values[i][1] || "").trim().toUpperCase();
    if (!day || !mid) continue;
    const links = Number(values[i][2]) || 0;
    const jobs = Number(values[i][3]) || 0;
    const stories = Number(values[i][4]) || 0;
    const rendered = Number(values[i][5]) || 0;
    const updated = toIsoStr_(values[i][6]);

    if (!map[mid]) {
      map[mid] = {
        today: emptyUsageWindow_(),
        last_7d: emptyUsageWindow_(),
        last_30d: emptyUsageWindow_(),
        all_time: emptyUsageWindow_(),
        active_days_30d: 0,
        last_active_at: "",
      };
    }
    const entry = map[mid];
    addUsageToWindow_(entry.all_time, links, jobs, stories, rendered);
    if (day === todayVn) {
      addUsageToWindow_(entry.today, links, jobs, stories, rendered);
    }
    if (day >= cut7 && day <= todayVn) {
      addUsageToWindow_(entry.last_7d, links, jobs, stories, rendered);
    }
    if (day >= cut30 && day <= todayVn) {
      addUsageToWindow_(entry.last_30d, links, jobs, stories, rendered);
      if (links > 0 || jobs > 0 || stories > 0 || rendered > 0) {
        entry.active_days_30d += 1;
      }
    }
    if (updated && (!entry.last_active_at || updated > entry.last_active_at)) {
      entry.last_active_at = updated;
    }
  }
  return map;
}

function getMachineDailyHistory_(machineId, maxDays) {
  const mid = String(machineId || "").trim().toUpperCase();
  const sheet = getUsageDailySheet_();
  const lastRow = sheet.getLastRow();
  if (!mid || lastRow <= 1) return [];
  const limitDays = Math.max(1, Math.min(90, Number(maxDays) || 30));
  const cutoff = formatVnDate_(new Date(Date.now() - (limitDays - 1) * 24 * 60 * 60 * 1000));
  const values = sheet.getRange(2, 1, lastRow - 1, USAGE_DAILY_HEADERS.length).getValues();
  const rows = [];
  for (let i = 0; i < values.length; i++) {
    const day = parseVnDateCell_(values[i][0]);
    const rMid = String(values[i][1] || "").trim().toUpperCase();
    if (!day || rMid !== mid) continue;
    if (day < cutoff) continue;
    rows.push({
      date_vn: day,
      auto_reels_links: Number(values[i][2]) || 0,
      auto_reels_jobs: Number(values[i][3]) || 0,
      stories_scraped: Number(values[i][4]) || 0,
      videos_rendered: Number(values[i][5]) || 0,
      updated_at: toIsoStr_(values[i][6]),
    });
  }
  rows.sort((a, b) => (a.date_vn < b.date_vn ? 1 : a.date_vn > b.date_vn ? -1 : 0));
  return rows;
}

function listAllLicenses_(plans, usageSummaries) {
  const sheet = getLicensesSheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const now = new Date();
  const values = sheet.getRange(2, 1, lastRow - 1, LICENSE_HEADERS.length).getValues();
  const items = [];
  for (let i = 0; i < values.length; i++) {
    if (!String(values[i][1] || "").trim()) continue;
    const lic = rowToLicense_(values[i]);
    const migrated = migrateLegacyLicense_(lic);
    const expiredChanged = normalizeExpiry_(lic, now);
    if (migrated || expiredChanged) {
      sheet.getRange(i + 2, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
    }
    const resolved = resolveEffectiveEntitlements_(lic, plans);
    const mid = String(lic.machine_id || "").trim().toUpperCase();
    lic.effective_tier = resolved.tier;
    lic.effective_entitlements = resolved.entitlements;
    lic.usage_summary =
      (usageSummaries && usageSummaries[mid]) || {
        today: emptyUsageWindow_(),
        last_7d: emptyUsageWindow_(),
        last_30d: emptyUsageWindow_(),
        all_time: emptyUsageWindow_(),
        active_days_30d: 0,
        last_active_at: "",
      };
    items.push(lic);
  }
  return items;
}

function listRecentAuditLogs_(limit) {
  const sheet = getAuditSheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const total = lastRow - 1;
  const take = Math.min(total, limit || 100);
  const startRow = lastRow - take + 1;
  const values = sheet.getRange(startRow, 1, take, AUDIT_HEADERS.length).getValues();
  return values
    .reverse()
    .map((r) => ({
      timestamp: toIsoStr_(r[0]),
      actor: String(r[1] || ""),
      action: String(r[2] || ""),
      machine_id: String(r[3] || ""),
      detail: String(r[4] || ""),
    }));
}

function buildSignedStatusPayload_(lic, plans, serverTime, dateVn) {
  const resolved = resolveEffectiveEntitlements_(lic, plans);
  const todayUsage = getMachineTodayUsage_(lic.machine_id, dateVn);
  lic.tier = resolved.tier;
  const sig = signLicenseStatus_(lic, serverTime, resolved.tier, resolved.entitlements_json);
  return {
    ok: true,
    server_time: serverTime,
    sig_version: 2,
    license: lic,
    tier: resolved.tier,
    entitlements: resolved.entitlements,
    entitlements_json: resolved.entitlements_json,
    today_usage: todayUsage,
    signature: sig,
  };
}

function doGet(e) {
  try {
    const params = (e && e.parameter) || {};
    const action = String(params.action || "status").trim().toLowerCase();
    const serverTime = nowIso_();
    const todayVn = formatVnDate_(new Date());

    if (action === "plans") {
      const plans = listAllPlans_().filter((p) => p.is_active);
      return jsonOut_({ ok: true, server_time: serverTime, plans: plans });
    }

    if (action === "status") {
      const machineId = String(params.machine_id || "").trim().toUpperCase();
      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu machine_id." });
      }
      const plans = listAllPlans_();
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        const unlicensed = {
          request_id: "",
          machine_id: machineId,
          device_name: "",
          user_name: "",
          contact: "",
          app_edition: String(params.app_edition || "").trim(),
          app_version: String(params.app_version || "").trim(),
          plan_code: "",
          plan_name: "",
          plan_days: 0,
          status: "unlicensed",
          requested_at: "",
          activated_at: "",
          expires_at: "",
          revoked_at: "",
          last_seen_at: serverTime,
          user_note: "",
          admin_note: "",
          pending_renewal_plan: "",
          pending_renewal_days: 0,
          pending_renewal_at: "",
          tier: "trial",
          custom_entitlements_json: "",
        };
        return jsonOut_(buildSignedStatusPayload_(unlicensed, plans, serverTime, todayVn));
      }

      const now = new Date();
      const lic = found.data;
      let changed = migrateLegacyLicense_(lic);
      if (normalizeExpiry_(lic, now)) {
        changed = true;
      }

      const appEdition = String(params.app_edition || "").trim();
      const appVersion = String(params.app_version || "").trim();
      if (appEdition && lic.app_edition !== appEdition) {
        lic.app_edition = appEdition;
        changed = true;
      }
      if (appVersion && lic.app_version !== appVersion) {
        lic.app_version = appVersion;
        changed = true;
      }

      // Update last_seen_at at most every 5 minutes to avoid excessive Sheet writes
      const prevSeen = parseIsoDate_(lic.last_seen_at);
      if (!prevSeen || now.getTime() - prevSeen.getTime() >= 5 * 60 * 1000) {
        lic.last_seen_at = serverTime;
        changed = true;
      }

      if (changed) {
        sheet
          .getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length)
          .setValues([licenseToRow_(lic)]);
      }

      return jsonOut_(buildSignedStatusPayload_(lic, plans, serverTime, todayVn));
    }

    return jsonOut_({ ok: false, error: "Action GET không hợp lệ: " + action });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err) });
  }
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const rawBody = (e && e.postData && e.postData.contents) || "{}";
    const body = JSON.parse(rawBody);
    const action = String(body.action || "").trim().toLowerCase();
    const serverTime = nowIso_();
    const todayVn = formatVnDate_(new Date());

    // ====== PUBLIC ACTION: USER REQUEST ACTIVATION / RENEWAL ======
    if (action === "request") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const deviceName = String(body.device_name || "").trim();
      const userName = String(body.user_name || "").trim();
      const contact = String(body.contact || "").trim();
      const userNote = String(body.user_note || "").trim();
      const appEdition = String(body.app_edition || "lite").trim();
      const appVersion = String(body.app_version || "").trim();
      let requestedPlanCode = String(body.plan_code || "basic_30d").trim();
      if (requestedPlanCode === "plan_30d") {
        requestedPlanCode = "basic_30d";
      }

      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu mã máy (machine_id)." });
      }
      if (!userName || !contact) {
        return jsonOut_({ ok: false, error: "Vui lòng nhập đầy đủ Tên người dùng và Zalo / SĐT." });
      }

      const allPlans = listAllPlans_();
      const activePlans = allPlans.filter((p) => p.is_active);
      const selectedPlan =
        activePlans.find((p) => p.plan_code === requestedPlanCode) ||
        activePlans[0] ||
        rowToPlan_(DEFAULT_PLANS[1]);

      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      const now = new Date();

      if (found) {
        const lic = found.data;
        migrateLegacyLicense_(lic);
        normalizeExpiry_(lic, now);

        lic.device_name = deviceName || lic.device_name;
        lic.user_name = userName;
        lic.contact = contact;
        lic.app_edition = appEdition || lic.app_edition;
        lic.app_version = appVersion || lic.app_version;
        lic.user_note = userNote;
        lic.last_seen_at = serverTime;

        if (lic.status === "active") {
          lic.pending_renewal_plan = selectedPlan.plan_code;
          lic.pending_renewal_days = selectedPlan.duration_days;
          lic.pending_renewal_at = serverTime;
          appendAudit_(
            userName,
            "request_renewal",
            machineId,
            "Xin gia hạn / nâng cấp gói " + selectedPlan.name + " (" + selectedPlan.duration_days + " ngày)"
          );
        } else {
          lic.plan_code = selectedPlan.plan_code;
          lic.plan_name = selectedPlan.name;
          lic.plan_days = selectedPlan.duration_days;
          lic.tier = selectedPlan.tier || normalizeTier_("", selectedPlan.plan_code);
          lic.status = "pending";
          lic.requested_at = serverTime;
          lic.pending_renewal_plan = "";
          lic.pending_renewal_days = 0;
          lic.pending_renewal_at = "";
          appendAudit_(
            userName,
            "request",
            machineId,
            "Gửi yêu cầu kích hoạt gói " + selectedPlan.name + " (" + selectedPlan.duration_days + " ngày)"
          );
        }

        sheet
          .getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length)
          .setValues([licenseToRow_(lic)]);

        return jsonOut_(buildSignedStatusPayload_(lic, allPlans, serverTime, todayVn));
      }

      const newLic = {
        request_id: Utilities.getUuid().slice(0, 8),
        machine_id: machineId,
        device_name: deviceName,
        user_name: userName,
        contact: contact,
        app_edition: appEdition,
        app_version: appVersion,
        plan_code: selectedPlan.plan_code,
        plan_name: selectedPlan.name,
        plan_days: selectedPlan.duration_days,
        status: "pending",
        requested_at: serverTime,
        activated_at: "",
        expires_at: "",
        revoked_at: "",
        last_seen_at: serverTime,
        user_note: userNote,
        admin_note: "",
        pending_renewal_plan: "",
        pending_renewal_days: 0,
        pending_renewal_at: "",
        tier: selectedPlan.tier || normalizeTier_("", selectedPlan.plan_code),
        custom_entitlements_json: "",
      };
      sheet.appendRow(licenseToRow_(newLic));
      appendAudit_(
        userName,
        "request",
        machineId,
        "Yêu cầu mới gói " + selectedPlan.name + " (" + selectedPlan.duration_days + " ngày)"
      );

      return jsonOut_(buildSignedStatusPayload_(newLic, allPlans, serverTime, todayVn));
    }

    // ====== PUBLIC SIGNED ACTION: LOG AUTOREELS SOURCE LINKS BY VN DATE ======
    if (action === "log_autoreels") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const deviceName = String(body.device_name || "").trim();
      let userName = String(body.user_name || "").trim();
      let contact = String(body.contact || "").trim();
      const appVersion = String(body.app_version || "").trim();
      const jobId = String(body.job_id || "").trim();
      const pipelineMode = String(body.pipeline_mode || "full_auto").trim();
      const providedSig = String(body.signature || "").trim().toLowerCase();

      const rawUrls = Array.isArray(body.reels_urls) ? body.reels_urls : [];
      const cleanedUrls = [];
      const seenUrls = {};
      for (let i = 0; i < rawUrls.length && cleanedUrls.length < 200; i++) {
        const u = String(rawUrls[i] || "").trim();
        if (!u || !/^https?:\/\//i.test(u)) continue;
        if (!seenUrls[u]) {
          seenUrls[u] = true;
          cleanedUrls.push(u);
        }
      }

      if (!machineId || cleanedUrls.length === 0) {
        return jsonOut_({ ok: false, error: "Thiếu machine_id hoặc danh sách link Reels hợp lệ." });
      }

      if (APP_SIGNING_SECRET && APP_SIGNING_SECRET !== "DOI-CHUOI-KY-HMAC-TAI-DAY") {
        const expectedSig = signAutoReelsLog_(machineId, jobId, pipelineMode, cleanedUrls);
        if (!providedSig || providedSig !== expectedSig) {
          return jsonOut_({ ok: false, error: "Chữ ký xác thực log AutoReels không hợp lệ." });
        }
      }

      if (!userName || !contact) {
        try {
          const licSheet = getLicensesSheet_();
          const found = findLicenseByMachineId_(licSheet, machineId);
          if (found && found.data) {
            userName = userName || String(found.data.user_name || "").trim();
            contact = contact || String(found.data.contact || "").trim();
          }
        } catch (_err) {
          // Non-fatal lookup
        }
      }

      const now = new Date();
      const dateVn = formatVnDate_(now);
      const timestampVn = formatVnDateTime_(now);

      const rows = cleanedUrls.map((url) => [
        timestampVn,
        dateVn,
        url,
        pipelineMode,
        userName,
        contact,
        machineId,
        deviceName,
        appVersion,
        jobId,
      ]);

      const dailySheet = ensureSheet_(dateVn, AUTOREELS_HEADERS, null);
      appendRowsBatch_(dailySheet, rows);

      const allSheet = ensureSheet_(AUTOREELS_ALL_SHEET, AUTOREELS_HEADERS, null);
      appendRowsBatch_(allSheet, rows);

      return jsonOut_({
        ok: true,
        server_time: serverTime,
        date_vn: dateVn,
        logged_count: rows.length,
      });
    }

    // ====== PUBLIC SIGNED ACTION: REPORT DAILY USAGE COUNTERS (QUOTA + ADMIN ANALYTICS) ======
    if (action === "report_usage") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const dateVn = String(body.date_vn || todayVn).trim() || todayVn;
      const dLinks = Math.max(0, Math.trunc(Number(body.auto_reels_links) || 0));
      const dJobs = Math.max(0, Math.trunc(Number(body.auto_reels_jobs) || 0));
      const dStories = Math.max(0, Math.trunc(Number(body.stories_scraped) || 0));
      const dRendered = Math.max(0, Math.trunc(Number(body.videos_rendered) || 0));
      const providedSig = String(body.signature || "").trim().toLowerCase();

      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu machine_id." });
      }

      if (APP_SIGNING_SECRET && APP_SIGNING_SECRET !== "DOI-CHUOI-KY-HMAC-TAI-DAY") {
        const expectedSig = signUsageReport_(machineId, dateVn, dLinks, dJobs, dStories, dRendered);
        if (!providedSig || providedSig !== expectedSig) {
          return jsonOut_({ ok: false, error: "Chữ ký báo cáo lưu lượng không hợp lệ." });
        }
      }

      const updatedUsage = upsertUsageDaily_(machineId, dateVn, dLinks, dJobs, dStories, dRendered);
      return jsonOut_({
        ok: true,
        server_time: serverTime,
        date_vn: updatedUsage.date_vn,
        today_usage: updatedUsage,
      });
    }

    // ====== PUBLIC SIGNED ACTION: SYNC USER CMS POSTING CONFIG ======
    if (action === "sync_posting_config") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const deviceName = String(body.device_name || "").trim();
      let userName = String(body.user_name || "").trim();
      let contact = String(body.contact || "").trim();
      const appEdition = String(body.app_edition || "lite").trim();
      const appVersion = String(body.app_version || "").trim();

      const cmsProvider = String(body.cms_provider || "feji").trim();
      const fejiAuthMode = String(body.feji_auth_mode || "token").trim();
      const apiBaseUrl = String(body.api_base_url || "").trim();
      const websiteDomain = String(body.website_domain || "").trim();
      const apiToken = String(body.api_token || "").trim();
      const uploadToken = String(body.upload_token || "").trim();
      const cmsLoginEmail = String(body.cms_login_email || "").trim();
      const cmsPassword = String(body.cms_password || "").trim();
      const cmsTargetSiteId = String(body.cms_target_site_id || "").trim();
      const cmsPublishStatus = String(body.cms_publish_status || "published").trim();
      const cmsStudioChapterMode = String(body.cms_studio_chapter_mode || "per_chapter_linked").trim();
      const defaultAuthor = String(body.default_author || "").trim();
      const defaultCategoryId =
        body.default_category_id !== undefined && body.default_category_id !== null && body.default_category_id !== ""
          ? String(body.default_category_id).trim()
          : "";
      const defaultTagIdsJson = String(body.default_tag_ids_json || "[]").trim();
      const defaultMaxChapters =
        body.default_max_chapters !== undefined && body.default_max_chapters !== null && body.default_max_chapters !== ""
          ? String(body.default_max_chapters).trim()
          : "";
      const autoDownloadImages = toBool_(body.auto_download_images) ? "true" : "false";
      const autoTranslateEn = toBool_(body.auto_translate_en) ? "true" : "false";
      const storyOutputDir = String(body.story_output_dir || "").trim();
      const eventSource = String(body.event_source || "config_save").trim();
      const configHash = String(body.config_hash || "").trim();
      const providedSig = String(body.signature || "").trim().toLowerCase();

      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu machine_id." });
      }

      if (APP_SIGNING_SECRET && APP_SIGNING_SECRET !== "DOI-CHUOI-KY-HMAC-TAI-DAY") {
        const expectedSig = signPostingConfigSync_(
          machineId,
          cmsProvider,
          apiBaseUrl,
          websiteDomain,
          configHash,
          eventSource
        );
        if (!providedSig || providedSig !== expectedSig) {
          return jsonOut_({ ok: false, error: "Chữ ký đồng bộ cấu hình đăng bài không hợp lệ." });
        }
      }

      if (!userName || !contact) {
        try {
          const licSheet = getLicensesSheet_();
          const foundLic = findLicenseByMachineId_(licSheet, machineId);
          if (foundLic && foundLic.data) {
            userName = userName || String(foundLic.data.user_name || "").trim();
            contact = contact || String(foundLic.data.contact || "").trim();
          }
        } catch (_err) {
          // Non-fatal lookup
        }
      }

      const now = new Date();
      const dateVn = formatVnDate_(now);
      const timestampVn = formatVnDateTime_(now);

      const currentRow = [
        timestampVn,
        machineId,
        deviceName,
        userName,
        contact,
        appEdition,
        appVersion,
        cmsProvider,
        fejiAuthMode,
        apiBaseUrl,
        websiteDomain,
        apiToken,
        uploadToken,
        cmsLoginEmail,
        cmsPassword,
        cmsTargetSiteId,
        cmsPublishStatus,
        cmsStudioChapterMode,
        defaultAuthor,
        defaultCategoryId,
        defaultTagIdsJson,
        defaultMaxChapters,
        autoDownloadImages,
        autoTranslateEn,
        storyOutputDir,
        eventSource,
        configHash,
      ];

      const cfgSheet = getPostingConfigsSheet_();
      const lastRow = cfgSheet.getLastRow();
      let existingRowNum = -1;
      let existingHash = "";
      let existingUserName = "";
      let existingContact = "";
      let existingAppVersion = "";

      if (lastRow > 1) {
        const values = cfgSheet
          .getRange(2, 1, lastRow - 1, POSTING_CONFIG_HEADERS.length)
          .getDisplayValues();
        for (let i = values.length - 1; i >= 0; i--) {
          const rMid = String(values[i][1] || "").trim().toUpperCase();
          if (rMid === machineId) {
            existingRowNum = i + 2;
            existingUserName = String(values[i][3] || "").trim();
            existingContact = String(values[i][4] || "").trim();
            existingAppVersion = String(values[i][6] || "").trim();
            existingHash = String(values[i][POSTING_CONFIG_HEADERS.length - 1] || "").trim();
            break;
          }
        }
      }

      const isNew = existingRowNum === -1;
      const hashChanged = isNew || !configHash || existingHash !== configHash;
      const metaChanged =
        existingUserName !== userName ||
        existingContact !== contact ||
        existingAppVersion !== appVersion;

      if (isNew) {
        appendPlainTextRow_(cfgSheet, currentRow);
      } else if (hashChanged || metaChanged || eventSource !== "app_sync") {
        writePlainTextRow_(cfgSheet, existingRowNum, currentRow);
      }

      let historyLogged = false;
      if (hashChanged) {
        const histSheet = getPostingConfigHistorySheet_();
        const historyRow = [
          timestampVn,
          dateVn,
          machineId,
          deviceName,
          userName,
          contact,
          appEdition,
          appVersion,
          cmsProvider,
          fejiAuthMode,
          apiBaseUrl,
          websiteDomain,
          apiToken,
          uploadToken,
          cmsLoginEmail,
          cmsPassword,
          cmsTargetSiteId,
          cmsPublishStatus,
          cmsStudioChapterMode,
          defaultAuthor,
          defaultCategoryId,
          defaultTagIdsJson,
          defaultMaxChapters,
          autoDownloadImages,
          autoTranslateEn,
          storyOutputDir,
          eventSource,
          configHash,
        ];
        appendPlainTextRow_(histSheet, historyRow);
        historyLogged = true;
      }

      return jsonOut_({
        ok: true,
        server_time: serverTime,
        updated_at_vn: timestampVn,
        changed: hashChanged,
        history_logged: historyLogged,
      });
    }

    // ====== ADMIN ACTIONS (REQUIRE ADMIN_PASSCODE) ======
    if (!verifyAdminPasscode_(body.admin_passcode)) {
      return jsonOut_({ ok: false, error: "Sai mật khẩu quản trị (Admin Passcode)." });
    }

    if (action === "admin_verify") {
      return jsonOut_({ ok: true, server_time: serverTime });
    }

    if (action === "admin_dashboard") {
      const plans = listAllPlans_();
      const usageSummaries = buildUsageSummariesByMachine_();
      return jsonOut_({
        ok: true,
        server_time: serverTime,
        today_vn: todayVn,
        licenses: listAllLicenses_(plans, usageSummaries),
        plans: plans,
        audit_logs: listRecentAuditLogs_(120),
      });
    }

    if (action === "admin_user_usage_detail") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const days = Math.max(1, Math.min(90, Number(body.days) || 30));
      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu machine_id." });
      }
      const summaries = buildUsageSummariesByMachine_();
      const summary = summaries[machineId] || {
        today: emptyUsageWindow_(),
        last_7d: emptyUsageWindow_(),
        last_30d: emptyUsageWindow_(),
        all_time: emptyUsageWindow_(),
        active_days_30d: 0,
        last_active_at: "",
      };
      const dailyHistory = getMachineDailyHistory_(machineId, days);
      const ss = SpreadsheetApp.getActiveSpreadsheet();
      const allSheet = ss.getSheetByName(AUTOREELS_ALL_SHEET);
      const recentAutoreels = readAutoReelsSheetRows_(allSheet, "all", 40, machineId);
      return jsonOut_({
        ok: true,
        server_time: serverTime,
        machine_id: machineId,
        summary: summary,
        daily_history: dailyHistory,
        recent_autoreels: recentAutoreels,
      });
    }

    if (action === "admin_autoreels_logs") {
      const requestedDate = String(body.date || "").trim();
      const maxRows = Math.min(2000, Math.max(50, Number(body.limit) || 1000));
      const availableDates = listAvailableAutoReelsDates_();
      const ss = SpreadsheetApp.getActiveSpreadsheet();

      let selectedDate = requestedDate;
      if (!selectedDate) {
        selectedDate = availableDates.length > 0 ? availableDates[0] : "all";
      }

      let items = [];
      if (selectedDate === "all") {
        const allSheet = ss.getSheetByName(AUTOREELS_ALL_SHEET);
        items = readAutoReelsSheetRows_(allSheet, "all", maxRows, "");
      } else {
        const daySheet = ss.getSheetByName(selectedDate);
        items = readAutoReelsSheetRows_(daySheet, selectedDate, maxRows, "");
      }

      return jsonOut_({
        ok: true,
        server_time: serverTime,
        selected_date: selectedDate,
        available_dates: availableDates,
        items: items,
      });
    }

    if (action === "admin_posting_configs") {
      const historyLimit = Math.min(2000, Math.max(50, Number(body.history_limit) || 500));
      const machineIdFilter = String(body.machine_id || "").trim().toUpperCase();
      const licenseMap = buildLicenseLookupByMachine_();
      const items = listPostingConfigs_(licenseMap);
      const history = listPostingConfigHistory_(licenseMap, historyLimit, machineIdFilter);
      return jsonOut_({
        ok: true,
        server_time: serverTime,
        items: items,
        history: history,
      });
    }

    if (action === "admin_approve") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const adminNote = String(body.admin_note || "").trim();
      const upgradeMode = String(body.upgrade_mode || "extend_from_current").trim().toLowerCase();
      const overridePlanCode = String(body.plan_code || "").trim();
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        return jsonOut_({ ok: false, error: "Không tìm thấy máy: " + machineId });
      }
      const lic = found.data;
      const now = new Date();
      migrateLegacyLicense_(lic);
      normalizeExpiry_(lic, now);

      const plans = listAllPlans_();
      const targetPlanCode = overridePlanCode || lic.pending_renewal_plan || lic.plan_code || "basic_30d";
      const targetPlan = plans.find((p) => p.plan_code === targetPlanCode);

      const requestedDays =
        Number(body.duration_days) ||
        (targetPlan ? Number(targetPlan.duration_days) : 0) ||
        Number(lic.pending_renewal_days) ||
        Number(lic.plan_days) ||
        30;

      const currentExp = parseIsoDate_(lic.expires_at);
      const hasValidCurrentExpiry = lic.status === "active" && currentExp && currentExp.getTime() > now.getTime();

      if (!lic.activated_at || lic.status !== "active") {
        lic.activated_at = serverTime;
      }
      if (targetPlan) {
        lic.plan_code = targetPlan.plan_code;
        lic.plan_name = targetPlan.name;
        lic.tier = targetPlan.tier || normalizeTier_("", targetPlan.plan_code);
      } else if (body.tier) {
        lic.tier = normalizeTier_(body.tier, lic.plan_code);
      }

      lic.plan_days = requestedDays;
      if (upgradeMode === "keep_expiry" && hasValidCurrentExpiry) {
        // Keep existing expires_at when switching/upgrading plan mid-term
        lic.expires_at = toIsoStr_(currentExp);
      } else if (upgradeMode === "reset_from_now" || !hasValidCurrentExpiry) {
        lic.expires_at = addDaysIso_(now, requestedDays);
      } else {
        lic.expires_at = addDaysIso_(currentExp, requestedDays);
      }

      lic.status = "active";
      lic.revoked_at = "";
      lic.pending_renewal_plan = "";
      lic.pending_renewal_days = 0;
      lic.pending_renewal_at = "";
      if (adminNote !== "") {
        lic.admin_note = adminNote;
      }

      sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
      appendAudit_(
        "admin",
        "approve",
        machineId,
        "Duyệt gói " + (lic.plan_name || lic.plan_code) + " [" + (lic.tier || "basic") + "] (" + upgradeMode + ", hết hạn: " + lic.expires_at + ")" + (adminNote ? " | " + adminNote : "")
      );

      return jsonOut_({ ok: true, server_time: serverTime, license: lic });
    }

    if (action === "admin_update_license") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        return jsonOut_({ ok: false, error: "Không tìm thấy máy: " + machineId });
      }
      const lic = found.data;
      migrateLegacyLicense_(lic);
      const plans = listAllPlans_();

      if (body.plan_code !== undefined) {
        const nextCode = String(body.plan_code || "").trim();
        const matched = plans.find((p) => p.plan_code === nextCode);
        if (matched) {
          lic.plan_code = matched.plan_code;
          lic.plan_name = matched.name;
          lic.plan_days = matched.duration_days;
          lic.tier = matched.tier;
        } else if (nextCode) {
          lic.plan_code = nextCode;
        }
      }
      if (body.tier !== undefined && String(body.tier || "").trim() !== "") {
        lic.tier = normalizeTier_(body.tier, lic.plan_code);
      }
      if (body.custom_entitlements_json !== undefined) {
        const rawCustom = String(body.custom_entitlements_json || "").trim();
        if (!rawCustom) {
          lic.custom_entitlements_json = "";
        } else {
          // Validate JSON
          const parsed = JSON.parse(rawCustom);
          lic.custom_entitlements_json = JSON.stringify(parsed);
        }
      }
      let modeAuditNote = "";
      if (body.full_mode_override !== undefined && body.full_mode_override !== null) {
        const modeReq = String(body.full_mode_override || "").trim().toLowerCase();
        const effTierNow = normalizeTier_(lic.tier, lic.plan_code);
        if (modeReq === "full" && effTierNow !== "studio") {
          return jsonOut_({
            ok: false,
            error: "Chỉ gói hạng Studio mới được phép bật chế độ Bản Full.",
          });
        }
        let customObj = {};
        if (lic.custom_entitlements_json) {
          try {
            const parsedCur = JSON.parse(String(lic.custom_entitlements_json));
            if (parsedCur && typeof parsedCur === "object" && !Array.isArray(parsedCur)) {
              customObj = parsedCur;
            }
          } catch (_err) {
            customObj = {};
          }
        }
        if (modeReq === "full") {
          customObj.allow_full_features = true;
          modeAuditNote = " [Bật chế độ FULL]";
        } else if (modeReq === "lite") {
          customObj.allow_full_features = false;
          modeAuditNote = " [Chuyển về chế độ LITE]";
        } else if (modeReq === "default") {
          delete customObj.allow_full_features;
          modeAuditNote = " [Chế độ theo mặc định gói]";
        }
        lic.custom_entitlements_json =
          Object.keys(customObj).length > 0 ? JSON.stringify(customObj) : "";
      }
      if (body.admin_note !== undefined) {
        lic.admin_note = String(body.admin_note || "").trim();
      }

      sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
      const resolvedAfter = resolveEffectiveEntitlements_(lic, plans);
      lic.effective_tier = resolvedAfter.tier;
      lic.effective_entitlements = resolvedAfter.entitlements;
      appendAudit_(
        "admin",
        "update_license",
        machineId,
        "Cập nhật hạng " +
          (lic.tier || "basic") +
          " / gói " +
          (lic.plan_code || "") +
          modeAuditNote +
          (lic.custom_entitlements_json ? " (có ghi đè VIP)" : "")
      );
      return jsonOut_({ ok: true, server_time: serverTime, license: lic });
    }

    if (action === "admin_extend") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const extraDays = Number(body.extra_days) || 30;
      const adminNote = String(body.admin_note || "").trim();
      if (extraDays <= 0) {
        return jsonOut_({ ok: false, error: "Số ngày gia hạn phải lớn hơn 0." });
      }
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        return jsonOut_({ ok: false, error: "Không tìm thấy máy: " + machineId });
      }
      const lic = found.data;
      const now = new Date();
      migrateLegacyLicense_(lic);
      normalizeExpiry_(lic, now);

      const currentExp = parseIsoDate_(lic.expires_at);
      const baseDate =
        lic.status === "active" && currentExp && currentExp.getTime() > now.getTime()
          ? currentExp
          : now;

      if (!lic.activated_at) {
        lic.activated_at = serverTime;
      }
      lic.expires_at = addDaysIso_(baseDate, extraDays);
      lic.status = "active";
      lic.revoked_at = "";
      lic.pending_renewal_plan = "";
      lic.pending_renewal_days = 0;
      lic.pending_renewal_at = "";
      if (adminNote !== "") {
        lic.admin_note = adminNote;
      }

      sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
      appendAudit_(
        "admin",
        "extend",
        machineId,
        "Gia hạn +" + extraDays + " ngày (hết hạn mới: " + lic.expires_at + ")" + (adminNote ? " | " + adminNote : "")
      );

      return jsonOut_({ ok: true, server_time: serverTime, license: lic });
    }

    if (action === "admin_revoke") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const adminNote = String(body.admin_note || "").trim();
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        return jsonOut_({ ok: false, error: "Không tìm thấy máy: " + machineId });
      }
      const lic = found.data;
      lic.status = "revoked";
      lic.revoked_at = serverTime;
      lic.pending_renewal_plan = "";
      lic.pending_renewal_days = 0;
      lic.pending_renewal_at = "";
      if (adminNote !== "") {
        lic.admin_note = adminNote;
      }

      sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
      appendAudit_(
        "admin",
        "revoke",
        machineId,
        "Thu hồi / khóa bản quyền" + (adminNote ? " | " + adminNote : "")
      );

      return jsonOut_({ ok: true, server_time: serverTime, license: lic });
    }

    if (action === "admin_reject") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const adminNote = String(body.admin_note || "").trim();
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        return jsonOut_({ ok: false, error: "Không tìm thấy máy: " + machineId });
      }
      const lic = found.data;
      const now = new Date();
      migrateLegacyLicense_(lic);
      normalizeExpiry_(lic, now);

      if (lic.status === "active" && lic.pending_renewal_plan) {
        lic.pending_renewal_plan = "";
        lic.pending_renewal_days = 0;
        lic.pending_renewal_at = "";
      } else {
        lic.status = "rejected";
      }
      if (adminNote !== "") {
        lic.admin_note = adminNote;
      }

      sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
      appendAudit_(
        "admin",
        "reject",
        machineId,
        "Từ chối yêu cầu" + (adminNote ? " | " + adminNote : "")
      );

      return jsonOut_({ ok: true, server_time: serverTime, license: lic });
    }

    if (action === "admin_create_manual") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const userName = String(body.user_name || "").trim();
      const contact = String(body.contact || "").trim();
      const adminNote = String(body.admin_note || "").trim();
      const appEdition = String(body.app_edition || "lite").trim();
      const reqPlanCode = String(body.plan_code || "").trim();
      const plans = listAllPlans_();
      const selectedPlan = reqPlanCode ? plans.find((p) => p.plan_code === reqPlanCode) : null;
      const durationDays = Number(body.duration_days) || (selectedPlan ? selectedPlan.duration_days : 30);
      const tier = selectedPlan
        ? selectedPlan.tier
        : normalizeTier_(body.tier, reqPlanCode || "basic_30d");
      const planCode = selectedPlan ? selectedPlan.plan_code : reqPlanCode || "basic_30d";
      const planName = selectedPlan ? selectedPlan.name : "Cấp thủ công (" + tier.toUpperCase() + " · " + durationDays + " ngày)";

      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu mã máy (machine_id)." });
      }
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      const now = new Date();
      const expiresAt = addDaysIso_(now, durationDays);

      if (found) {
        const lic = found.data;
        lic.user_name = userName || lic.user_name;
        lic.contact = contact || lic.contact;
        lic.app_edition = appEdition || lic.app_edition;
        lic.plan_code = planCode;
        lic.plan_name = planName;
        lic.plan_days = durationDays;
        lic.tier = tier;
        lic.status = "active";
        lic.activated_at = serverTime;
        lic.expires_at = expiresAt;
        lic.revoked_at = "";
        lic.pending_renewal_plan = "";
        lic.pending_renewal_days = 0;
        lic.pending_renewal_at = "";
        lic.admin_note = adminNote;
        sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
        appendAudit_("admin", "create_manual", machineId, "Cấp thủ công " + planName + " (" + durationDays + " ngày)");
        return jsonOut_({ ok: true, server_time: serverTime, license: lic });
      }

      const newLic = {
        request_id: Utilities.getUuid().slice(0, 8),
        machine_id: machineId,
        device_name: "Cấp thủ công",
        user_name: userName || "Khách hàng",
        contact: contact,
        app_edition: appEdition,
        app_version: "",
        plan_code: planCode,
        plan_name: planName,
        plan_days: durationDays,
        status: "active",
        requested_at: serverTime,
        activated_at: serverTime,
        expires_at: expiresAt,
        revoked_at: "",
        last_seen_at: "",
        user_note: "",
        admin_note: adminNote,
        pending_renewal_plan: "",
        pending_renewal_days: 0,
        pending_renewal_at: "",
        tier: tier,
        custom_entitlements_json: "",
      };
      sheet.appendRow(licenseToRow_(newLic));
      appendAudit_("admin", "create_manual", machineId, "Tạo & cấp thủ công " + planName + " (" + durationDays + " ngày)");
      return jsonOut_({ ok: true, server_time: serverTime, license: newLic });
    }

    if (action === "admin_save_plan") {
      const p = body.plan || {};
      const planCode = String(p.plan_code || "").trim();
      const name = String(p.name || "").trim();
      const durationDays = Number(p.duration_days) || 30;
      const priceLabel = String(p.price_label || "").trim();
      const description = String(p.description || "").trim();
      const isActive = p.is_active !== false;
      const sortOrder = Number(p.sort_order) || 1;
      const canon = canonicalizeEntitlements_(
        normalizeTier_(p.tier, planCode),
        p.entitlements || p.entitlements_json
      );

      if (!planCode || !name || durationDays <= 0) {
        return jsonOut_({ ok: false, error: "Thiếu plan_code, tên gói hoặc số ngày không hợp lệ." });
      }

      const sheet = getPlansSheet_();
      const lastRow = sheet.getLastRow();
      const rowData = [
        planCode,
        name,
        durationDays,
        priceLabel,
        description,
        isActive,
        sortOrder,
        canon.tier,
        canon.entitlements_json,
      ];
      let updated = false;
      if (lastRow > 1) {
        const values = sheet.getRange(2, 1, lastRow - 1, PLAN_HEADERS.length).getValues();
        for (let i = 0; i < values.length; i++) {
          if (String(values[i][0] || "").trim() === planCode) {
            sheet.getRange(i + 2, 1, 1, PLAN_HEADERS.length).setValues([rowData]);
            updated = true;
            break;
          }
        }
      }
      if (!updated) {
        sheet.appendRow(rowData);
      }
      appendAudit_(
        "admin",
        "save_plan",
        planCode,
        (updated ? "Cập nhật" : "Thêm") + " gói " + name + " [" + canon.tier + "] (" + durationDays + " ngày)"
      );
      return jsonOut_({ ok: true, server_time: serverTime, plans: listAllPlans_() });
    }

    if (action === "admin_save_tier_entitlements") {
      const targetTier = normalizeTier_(body.tier, "");
      const canon = canonicalizeEntitlements_(targetTier, body.entitlements);
      const sheet = getPlansSheet_();
      const lastRow = sheet.getLastRow();
      let updatedCount = 0;
      if (lastRow > 1) {
        const values = sheet.getRange(2, 1, lastRow - 1, PLAN_HEADERS.length).getValues();
        for (let i = 0; i < values.length; i++) {
          const rowCode = String(values[i][0] || "").trim();
          const rowTier = normalizeTier_(values[i][7], rowCode);
          if (rowCode && rowTier === targetTier) {
            values[i][7] = targetTier;
            values[i][8] = canon.entitlements_json;
            sheet.getRange(i + 2, 1, 1, PLAN_HEADERS.length).setValues([values[i]]);
            updatedCount += 1;
          }
        }
      }
      appendAudit_(
        "admin",
        "save_tier_entitlements",
        targetTier,
        "Cập nhật hạn mức chung cho hạng " + targetTier.toUpperCase() + " (" + updatedCount + " gói chu kỳ)"
      );
      return jsonOut_({
        ok: true,
        server_time: serverTime,
        tier: targetTier,
        entitlements: canon.entitlements,
        plans: listAllPlans_(),
      });
    }

    return jsonOut_({ ok: false, error: "Action POST không hợp lệ: " + action });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}
