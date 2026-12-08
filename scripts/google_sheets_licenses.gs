/**
 * ============================================================================
 * AutoReel Studio — Google Apps Script Quản Lý & Cấp Bản Quyền (License Lock)
 * ============================================================================
 *
 * HƯỚNG DẪN CÀI ĐẶT NHANH (chỉ làm 1 lần):
 * 1. Tạo một Google Sheet mới (VD: "AutoReel Studio - Bản quyền").
 * 2. Trên thanh menu Google Sheet chọn: Tiện ích mở rộng (Extensions) -> Apps Script.
 * 3. Xóa code mẫu cũ và dán toàn bộ nội dung file này vào.
 * 4. Đổi 2 hằng số bảo mật bên dưới:
 *      - ADMIN_PASSCODE: Mật khẩu đăng nhập vào Web Admin (tự đặt chuỗi mạnh).
 *      - APP_SIGNING_SECRET: Chuỗi bí mật ký HMAC (khớp với LICENSE_SIGNING_SECRET trong app).
 * 5. Nhấn Lưu (Ctrl+S), sau đó nhấn "Triển khai" (Deploy) -> "Tùy chọn triển khai mới" (New deployment).
 * 6. Chọn loại "Ứng dụng web" (Web app):
 *      - Thực thi với tư cách (Execute as): Tôi (Me)
 *      - Ai có quyền truy cập (Who has access): Bất kỳ ai (Anyone)
 * 7. Nhấn Deploy, cấp quyền cho Google Sheet và copy đường dẫn Web App URL (dạng https://script.google.com/macros/s/.../exec).
 * 8. Gửi URL này để gắn vào app Desktop (DEFAULT_LICENSE_SHEET_URL) và Web Admin.
 *
 * GHI CHÚ:
 * - Khi chạy lần đầu, script tự tạo 3 tab: "Licenses", "Plans" (có sẵn Gói 30 ngày) và "AuditLogs".
 * - API công khai (App Desktop) CHỈ có thể: xem danh sách gói, kiểm tra trạng thái đúng machine_id của mình, và gửi yêu cầu xin kích hoạt/gia hạn.
 * - Toàn bộ thao tác duyệt / gia hạn / thu hồi / quản lý gói đều yêu cầu ADMIN_PASSCODE.
 */

// ====== CẤU HÌNH BẢO MẬT (BẮT BUỘC ĐỔI TRƯỚC KHI DEPLOY) ======
const ADMIN_PASSCODE = "DOI-MAT-KHAU-ADMIN-TAI-DAY";
const APP_SIGNING_SECRET = "DOI-CHUOI-KY-HMAC-TAI-DAY";

const LICENSES_SHEET = "Licenses";
const PLANS_SHEET = "Plans";
const AUDIT_SHEET = "AuditLogs";
const AUTOREELS_ALL_SHEET = "AutoReels_All";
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
];

const PLAN_HEADERS = [
  "plan_code",
  "name",
  "duration_days",
  "price_label",
  "description",
  "is_active",
  "sort_order",
];

const AUDIT_HEADERS = [
  "timestamp",
  "actor",
  "action",
  "machine_id",
  "detail",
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

const DEFAULT_PLANS = [
  [
    "plan_30d",
    "Gói 30 ngày",
    30,
    "Liên hệ Admin",
    "Mở khóa toàn bộ tính năng AutoReel Studio trong 30 ngày",
    true,
    1,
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

function signLicenseStatus_(licObj, serverTime) {
  if (!APP_SIGNING_SECRET) return "";
  const canonical = [
    String(licObj.machine_id || "").trim(),
    String(licObj.status || "").trim(),
    String(licObj.plan_code || "").trim(),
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

function formatVnDate_(d) {
  return Utilities.formatDate(d, VN_TIMEZONE, "yyyy-MM-dd");
}

function formatVnDateTime_(d) {
  return Utilities.formatDate(d, VN_TIMEZONE, "yyyy-MM-dd HH:mm:ss");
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

function readAutoReelsSheetRows_(sheet, sheetKey, maxRows) {
  if (!sheet) return [];
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const limit = Math.max(1, Number(maxRows) || 1000);
  const startRow = Math.max(2, lastRow - limit + 1);
  const numRows = lastRow - startRow + 1;
  const values = sheet
    .getRange(startRow, 1, numRows, AUTOREELS_HEADERS.length)
    .getDisplayValues();
  const items = [];
  for (let i = values.length - 1; i >= 0; i--) {
    const r = values[i];
    const url = String(r[2] || "").trim();
    if (!url) continue;
    items.push({
      row_id: sheetKey + "-" + String(startRow + i),
      timestamp_vn: String(r[0] || "").trim(),
      date_vn: String(r[1] || "").trim(),
      reels_url: url,
      pipeline_mode: String(r[3] || "full_auto").trim(),
      user_name: String(r[4] || "").trim(),
      contact: String(r[5] || "").trim(),
      machine_id: String(r[6] || "").trim(),
      device_name: String(r[7] || "").trim(),
      app_version: String(r[8] || "").trim(),
      job_id: String(r[9] || "").trim(),
    });
  }
  return items;
}

function verifyAdminPasscode_(provided) {
  const configured = String(ADMIN_PASSCODE || "").trim();
  if (!configured) return false;
  return String(provided || "").trim() === configured;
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
  }
  return sheet;
}

function getLicensesSheet_() {
  return ensureSheet_(LICENSES_SHEET, LICENSE_HEADERS, null);
}

function getPlansSheet_() {
  return ensureSheet_(PLANS_SHEET, PLAN_HEADERS, DEFAULT_PLANS);
}

function getAuditSheet_() {
  return ensureSheet_(AUDIT_SHEET, AUDIT_HEADERS, null);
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
  return {
    plan_code: String(row[0] || "").trim(),
    name: String(row[1] || "").trim(),
    duration_days: Number(row[2]) || 30,
    price_label: String(row[3] || "").trim(),
    description: String(row[4] || "").trim(),
    is_active: toBool_(row[5]),
    sort_order: Number(row[6]) || 1,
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

function listAllLicenses_() {
  const sheet = getLicensesSheet_();
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return [];
  const now = new Date();
  const values = sheet.getRange(2, 1, lastRow - 1, LICENSE_HEADERS.length).getValues();
  const items = [];
  for (let i = 0; i < values.length; i++) {
    if (!String(values[i][1] || "").trim()) continue;
    const lic = rowToLicense_(values[i]);
    if (normalizeExpiry_(lic, now)) {
      sheet.getRange(i + 2, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
    }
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

function doGet(e) {
  try {
    const params = (e && e.parameter) || {};
    const action = String(params.action || "status").trim().toLowerCase();
    const serverTime = nowIso_();

    if (action === "plans") {
      const plans = listAllPlans_().filter((p) => p.is_active);
      return jsonOut_({ ok: true, server_time: serverTime, plans: plans });
    }

    if (action === "status") {
      const machineId = String(params.machine_id || "").trim().toUpperCase();
      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu machine_id." });
      }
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
        };
        return jsonOut_({
          ok: true,
          server_time: serverTime,
          license: unlicensed,
          signature: signLicenseStatus_(unlicensed, serverTime),
        });
      }

      const now = new Date();
      const lic = found.data;
      let changed = normalizeExpiry_(lic, now);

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

      return jsonOut_({
        ok: true,
        server_time: serverTime,
        license: lic,
        signature: signLicenseStatus_(lic, serverTime),
      });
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

    // ====== PUBLIC ACTION: USER REQUEST ACTIVATION / RENEWAL ======
    if (action === "request") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const deviceName = String(body.device_name || "").trim();
      const userName = String(body.user_name || "").trim();
      const contact = String(body.contact || "").trim();
      const userNote = String(body.user_note || "").trim();
      const appEdition = String(body.app_edition || "lite").trim();
      const appVersion = String(body.app_version || "").trim();
      const requestedPlanCode = String(body.plan_code || "plan_30d").trim();

      if (!machineId) {
        return jsonOut_({ ok: false, error: "Thiếu mã máy (machine_id)." });
      }
      if (!userName || !contact) {
        return jsonOut_({ ok: false, error: "Vui lòng nhập đầy đủ Tên người dùng và Zalo / SĐT." });
      }

      const plans = listAllPlans_().filter((p) => p.is_active);
      const selectedPlan =
        plans.find((p) => p.plan_code === requestedPlanCode) ||
        plans[0] ||
        rowToPlan_(DEFAULT_PLANS[0]);

      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      const now = new Date();

      if (found) {
        const lic = found.data;
        normalizeExpiry_(lic, now);

        lic.device_name = deviceName || lic.device_name;
        lic.user_name = userName;
        lic.contact = contact;
        lic.app_edition = appEdition || lic.app_edition;
        lic.app_version = appVersion || lic.app_version;
        lic.user_note = userNote;
        lic.last_seen_at = serverTime;

        if (lic.status === "active") {
          // Keep current active license running while queueing a renewal request
          lic.pending_renewal_plan = selectedPlan.plan_code;
          lic.pending_renewal_days = selectedPlan.duration_days;
          lic.pending_renewal_at = serverTime;
          appendAudit_(
            userName,
            "request_renewal",
            machineId,
            "Xin gia hạn gói " + selectedPlan.name + " (" + selectedPlan.duration_days + " ngày)"
          );
        } else {
          lic.plan_code = selectedPlan.plan_code;
          lic.plan_name = selectedPlan.name;
          lic.plan_days = selectedPlan.duration_days;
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

        return jsonOut_({
          ok: true,
          server_time: serverTime,
          license: lic,
          signature: signLicenseStatus_(lic, serverTime),
        });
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
      };
      sheet.appendRow(licenseToRow_(newLic));
      appendAudit_(
        userName,
        "request",
        machineId,
        "Yêu cầu mới gói " + selectedPlan.name + " (" + selectedPlan.duration_days + " ngày)"
      );

      return jsonOut_({
        ok: true,
        server_time: serverTime,
        license: newLic,
        signature: signLicenseStatus_(newLic, serverTime),
      });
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

      // Enrich user_name / contact from Licenses sheet if missing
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

    // ====== ADMIN ACTIONS (REQUIRE ADMIN_PASSCODE) ======
    if (!verifyAdminPasscode_(body.admin_passcode)) {
      return jsonOut_({ ok: false, error: "Sai mật khẩu quản trị (Admin Passcode)." });
    }

    if (action === "admin_verify") {
      return jsonOut_({ ok: true, server_time: serverTime });
    }

    if (action === "admin_dashboard") {
      return jsonOut_({
        ok: true,
        server_time: serverTime,
        licenses: listAllLicenses_(),
        plans: listAllPlans_(),
        audit_logs: listRecentAuditLogs_(120),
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
        items = readAutoReelsSheetRows_(allSheet, "all", maxRows);
      } else {
        const daySheet = ss.getSheetByName(selectedDate);
        items = readAutoReelsSheetRows_(daySheet, selectedDate, maxRows);
      }

      return jsonOut_({
        ok: true,
        server_time: serverTime,
        selected_date: selectedDate,
        available_dates: availableDates,
        items: items,
      });
    }

    if (action === "admin_approve") {
      const machineId = String(body.machine_id || "").trim().toUpperCase();
      const adminNote = String(body.admin_note || "").trim();
      const sheet = getLicensesSheet_();
      const found = findLicenseByMachineId_(sheet, machineId);
      if (!found) {
        return jsonOut_({ ok: false, error: "Không tìm thấy máy: " + machineId });
      }
      const lic = found.data;
      const now = new Date();
      normalizeExpiry_(lic, now);

      const requestedDays = Number(body.duration_days) || Number(lic.pending_renewal_days) || Number(lic.plan_days) || 30;
      const currentExp = parseIsoDate_(lic.expires_at);
      const baseDate =
        lic.status === "active" && currentExp && currentExp.getTime() > now.getTime()
          ? currentExp
          : now;

      if (!lic.activated_at || lic.status !== "active") {
        lic.activated_at = serverTime;
      }
      if (lic.pending_renewal_plan) {
        const plans = listAllPlans_();
        const renewalPlan = plans.find((p) => p.plan_code === lic.pending_renewal_plan);
        if (renewalPlan) {
          lic.plan_code = renewalPlan.plan_code;
          lic.plan_name = renewalPlan.name;
        }
      }
      lic.plan_days = requestedDays;
      lic.expires_at = addDaysIso_(baseDate, requestedDays);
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
        "Duyệt +" + requestedDays + " ngày (hết hạn: " + lic.expires_at + ")" + (adminNote ? " | " + adminNote : "")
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
      const durationDays = Number(body.duration_days) || 30;
      const adminNote = String(body.admin_note || "").trim();
      const appEdition = String(body.app_edition || "lite").trim();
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
        lic.plan_code = "manual_" + durationDays + "d";
        lic.plan_name = "Cấp thủ công (" + durationDays + " ngày)";
        lic.plan_days = durationDays;
        lic.status = "active";
        lic.activated_at = serverTime;
        lic.expires_at = expiresAt;
        lic.revoked_at = "";
        lic.pending_renewal_plan = "";
        lic.pending_renewal_days = 0;
        lic.pending_renewal_at = "";
        lic.admin_note = adminNote;
        sheet.getRange(found.rowNum, 1, 1, LICENSE_HEADERS.length).setValues([licenseToRow_(lic)]);
        appendAudit_("admin", "create_manual", machineId, "Cấp thủ công " + durationDays + " ngày");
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
        plan_code: "manual_" + durationDays + "d",
        plan_name: "Cấp thủ công (" + durationDays + " ngày)",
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
      };
      sheet.appendRow(licenseToRow_(newLic));
      appendAudit_("admin", "create_manual", machineId, "Tạo & cấp thủ công " + durationDays + " ngày");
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

      if (!planCode || !name || durationDays <= 0) {
        return jsonOut_({ ok: false, error: "Thiếu plan_code, tên gói hoặc số ngày không hợp lệ." });
      }

      const sheet = getPlansSheet_();
      const lastRow = sheet.getLastRow();
      const rowData = [planCode, name, durationDays, priceLabel, description, isActive, sortOrder];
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
      appendAudit_("admin", "save_plan", planCode, (updated ? "Cập nhật" : "Thêm") + " gói " + name + " (" + durationDays + " ngày)");
      return jsonOut_({ ok: true, server_time: serverTime, plans: listAllPlans_() });
    }

    return jsonOut_({ ok: false, error: "Action POST không hợp lệ: " + action });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}
