/**
 * ============================================================================
 * AutoReel Studio — Google Apps Script lưu & đồng bộ Báo lỗi Site Truyện
 * ============================================================================
 *
 * HƯỚNG DẪN CÀI ĐẶT NHANH (chỉ làm 1 lần):
 * 1. Tạo một Google Sheet mới (VD: "AutoReel Studio - Báo lỗi Site").
 * 2. Trên thanh menu Google Sheet chọn: Tiện ích mở rộng (Extensions) -> Apps Script.
 * 3. Xóa code mẫu cũ và dán toàn bộ nội dung file này vào.
 * 4. (Tùy chọn) Đặt chuỗi bí mật cho SCRIPT_SECRET bên dưới (nếu muốn khóa API).
 * 5. Nhấn Lưu (Ctrl+S), sau đó nhấn "Triển khai" (Deploy) -> "Tùy chọn triển khai mới" (New deployment).
 * 6. Chọn loại "Ứng dụng web" (Web app):
 *      - Thực thi với tư cách (Execute as): Tôi (Me)
 *      - Ai có quyền truy cập (Who has access): Bất kỳ ai (Anyone)
 * 7. Nhấn Deploy, cấp quyền cho Google Sheet và copy đường dẫn Web App URL (dạng https://script.google.com/macros/s/.../exec).
 * 8. Dán URL đó vào tab "Báo lỗi -> Kết nối Google Sheets" trong app AutoReel Studio (hoặc set ISSUE_TRACKER_SHEET_URL khi build).
 *
 * PHÂN QUYỀN & CẬP NHẬT TRẠNG THÁI (Admin):
 * - Người dùng trên app CHỈ có thể Xem danh sách và Gửi báo cáo mới.
 * - Quản trị viên tự đổi cột "status" trực tiếp trên Google Sheet sang:
 *     "Chưa cập nhật" | "Đang xử lý" | "Đã cập nhật"
 *   và điền ghi chú vào cột "fix_note" (tùy chọn điền "fixed_at"). Tab Báo lỗi trên app sẽ tự cập nhật theo Sheet.
 */

const SHEET_NAME = "SiteIssues";
// Đặt chuỗi bí mật nếu muốn yêu cầu secret (để trống "" nếu không dùng secret)
const SCRIPT_SECRET = "";

const HEADERS = [
  "id",
  "domain",
  "cms_target_domain",
  "sample_url",
  "issue_type",
  "source_mode",
  "story_title",
  "parser_used",
  "scraped_chapters",
  "expected_chapters",
  "error_message",
  "user_note",
  "occurrence_count",
  "status",
  "fix_note",
  "first_seen_at",
  "last_seen_at",
  "fixed_at",
];

const STATUS_UNFIXED = "Chưa cập nhật";
const STATUS_IN_PROGRESS = "Đang xử lý";
const STATUS_FIXED = "Đã cập nhật";

function getOrCreateIssuesSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(SHEET_NAME);
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(HEADERS);
    const headerRange = sheet.getRange(1, 1, 1, HEADERS.length);
    headerRange.setFontWeight("bold");
    headerRange.setBackground("#18181b");
    headerRange.setFontColor("#f4f4f5");
    sheet.setFrozenRows(1);

    const statusCol = HEADERS.indexOf("status") + 1;
    const rule = SpreadsheetApp.newDataValidation()
      .requireValueInList([STATUS_UNFIXED, STATUS_IN_PROGRESS, STATUS_FIXED], true)
      .setAllowInvalid(true)
      .build();
    sheet.getRange(2, statusCol, 1000, 1).setDataValidation(rule);
  }
  return sheet;
}

function normalizeStatusValue_(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (s === "đã cập nhật" || s === "da cap nhat" || s === "fixed" || s === "done" || s === "true") {
    return STATUS_FIXED;
  }
  if (s === "đang xử lý" || s === "dang xu ly" || s === "in_progress" || s === "processing") {
    return STATUS_IN_PROGRESS;
  }
  return STATUS_UNFIXED;
}

function jsonOut_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}

function checkSecret_(provided) {
  if (!SCRIPT_SECRET) return true;
  return String(provided || "").trim() === SCRIPT_SECRET;
}

function rowToObject_(rowValues) {
  const obj = {};
  for (let i = 0; i < HEADERS.length; i++) {
    obj[HEADERS[i]] = rowValues[i] !== undefined ? rowValues[i] : "";
  }
  const st = normalizeStatusValue_(obj.status);
  obj.status = st;
  obj.is_fixed = st === STATUS_FIXED;
  obj.occurrence_count = Number(obj.occurrence_count) || 1;
  obj.scraped_chapters =
    obj.scraped_chapters === "" || obj.scraped_chapters === null ? null : Number(obj.scraped_chapters);
  obj.expected_chapters =
    obj.expected_chapters === "" || obj.expected_chapters === null ? null : Number(obj.expected_chapters);
  return obj;
}

function doGet(e) {
  try {
    const secret = (e && e.parameter && e.parameter.secret) || "";
    if (!checkSecret_(secret)) {
      return jsonOut_({ ok: false, error: "Invalid secret token" });
    }

    const sheet = getOrCreateIssuesSheet_();
    const lastRow = sheet.getLastRow();
    if (lastRow <= 1) {
      return jsonOut_({ ok: true, items: [] });
    }

    const values = sheet.getRange(2, 1, lastRow - 1, HEADERS.length).getValues();
    const items = values
      .filter((r) => String(r[1] || "").trim() !== "" || String(r[3] || "").trim() !== "")
      .map(rowToObject_);

    return jsonOut_({ ok: true, items: items });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err) });
  }
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    if (!checkSecret_(body.secret || "")) {
      return jsonOut_({ ok: false, error: "Invalid secret token" });
    }

    const action = String(body.action || "report").trim().toLowerCase();
    // Bảo mật: Endpoint công khai chỉ cho phép gửi báo cáo mới; cập nhật trạng thái do Admin thao tác trực tiếp trên Sheet
    if (action !== "report") {
      return jsonOut_({
        ok: false,
        error: "Thao tác không được phép. Trạng thái được Admin cập nhật trực tiếp trên Google Sheets.",
      });
    }

    const sheet = getOrCreateIssuesSheet_();
    const nowIso = new Date().toISOString();

    const domain = String(body.domain || "").trim().toLowerCase();
    const cmsTarget = String(body.cms_target_domain || "").trim().toLowerCase();
    const issueType = String(body.issue_type || "missing_chapters").trim();
    const sampleUrl = String(body.sample_url || body.url || "").trim();
    const sourceMode = String(body.source_mode || "manual").trim();
    const storyTitle = String(body.story_title || "").trim();
    const parserUsed = String(body.parser_used || "").trim();
    const scrapedCh = body.scraped_chapters !== null && body.scraped_chapters !== undefined ? body.scraped_chapters : "";
    const expectedCh = body.expected_chapters !== null && body.expected_chapters !== undefined ? body.expected_chapters : "";
    const errMsg = String(body.error_message || "").trim();
    const userNote = String(body.user_note || "").trim();

    if (!domain && !sampleUrl) {
      return jsonOut_({ ok: false, error: "Thiếu domain hoặc link trang nguồn." });
    }

    const dedupDomainKey = issueType === "cms_publish_error" ? (cmsTarget || domain) : domain;
    const lastRow = sheet.getLastRow();
    if (lastRow > 1) {
      const colIdx = {};
      HEADERS.forEach((h, i) => (colIdx[h] = i));
      const allRows = sheet.getRange(2, 1, lastRow - 1, HEADERS.length).getValues();
      for (let r = allRows.length - 1; r >= 0; r--) {
        const row = allRows[r];
        const rowType = String(row[colIdx.issue_type] || "").trim();
        const rowDomainKey =
          rowType === "cms_publish_error"
            ? String(row[colIdx.cms_target_domain] || row[colIdx.domain] || "").trim().toLowerCase()
            : String(row[colIdx.domain] || "").trim().toLowerCase();
        const rowStatus = normalizeStatusValue_(row[colIdx.status]);

        if (rowDomainKey === dedupDomainKey && rowType === issueType && rowStatus !== STATUS_FIXED) {
          const sheetRowNum = r + 2;
          const nextCount = (Number(row[colIdx.occurrence_count]) || 1) + 1;
          row[colIdx.occurrence_count] = nextCount;
          if (sampleUrl) row[colIdx.sample_url] = sampleUrl;
          if (cmsTarget) row[colIdx.cms_target_domain] = cmsTarget;
          row[colIdx.source_mode] = sourceMode || row[colIdx.source_mode];
          if (storyTitle) row[colIdx.story_title] = storyTitle;
          if (parserUsed) row[colIdx.parser_used] = parserUsed;
          if (scrapedCh !== "") row[colIdx.scraped_chapters] = scrapedCh;
          if (expectedCh !== "") row[colIdx.expected_chapters] = expectedCh;
          if (errMsg) row[colIdx.error_message] = errMsg;
          if (userNote) {
            const oldNote = String(row[colIdx.user_note] || "").trim();
            if (!oldNote) {
              row[colIdx.user_note] = userNote;
            } else if (oldNote.indexOf(userNote) === -1) {
              row[colIdx.user_note] = oldNote + "\n---\n" + userNote;
            }
          }
          row[colIdx.last_seen_at] = nowIso;
          sheet.getRange(sheetRowNum, 1, 1, HEADERS.length).setValues([row]);
          return jsonOut_({ ok: true, deduplicated: true, item: rowToObject_(row) });
        }
      }
    }

    const newId = Utilities.getUuid().slice(0, 8);
    const newRow = [
      newId,
      domain,
      cmsTarget,
      sampleUrl,
      issueType,
      sourceMode,
      storyTitle,
      parserUsed,
      scrapedCh,
      expectedCh,
      errMsg,
      userNote,
      1,
      STATUS_UNFIXED,
      "",
      nowIso,
      nowIso,
      "",
    ];
    sheet.appendRow(newRow);
    return jsonOut_({ ok: true, deduplicated: false, item: rowToObject_(newRow) });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}
