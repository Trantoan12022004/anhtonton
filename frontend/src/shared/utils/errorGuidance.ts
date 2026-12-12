export type ErrorCategory = "user_input" | "resource" | "transient" | "cancelled" | "system";

export interface UiErrorDiagnosis {
  category: ErrorCategory;
  summary: string;
  guidance: string | null;
  isReportable: boolean;
}

const KNOWN_VIDEO_PLATFORM_SUFFIXES = [
  "facebook.com",
  "fb.com",
  "fb.watch",
  "fb.gg",
  "instagram.com",
  "tiktok.com",
  "youtube.com",
  "youtu.be",
  "vimeo.com",
  "dailymotion.com",
  "twitter.com",
  "x.com",
  "threads.net",
  "threads.com",
  "bilibili.com",
  "douyin.com",
];

const KNOWN_STORY_DOMAIN_SUFFIXES = [
  "treeiq.biz",
  "feji.io",
  "zaply.live",
  "teasy.live",
  "cotich.net",
  "magfeeds.net",
  "bilgireis.com",
  "tinyhousewow.com",
  "chosouthrussianovcharka.com",
  "germanycar.com.vn",
  "hadu.io.vn",
  "idolsgift.com",
  "fast2tricks.com",
  "energy-myhealth.com",
];

const STORY_PATH_HINT_RE =
  /(?:\/stories\/|\/story\/|\/blog\/|\/chapter[-_/]\d+|\/part[-_/]\d+|\/novel\/|\/book\/)/i;

function hostMatchesSuffix(host: string, suffixes: string[]): boolean {
  const clean = (host || "").trim().toLowerCase().split(":")[0];
  if (!clean) return false;
  return suffixes.some((s) => clean === s || clean.endsWith(`.${s}`));
}

export function looksLikeStoryArticleUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    const host = parsed.hostname.toLowerCase();
    if (hostMatchesSuffix(host, KNOWN_VIDEO_PLATFORM_SUFFIXES)) return false;
    if (hostMatchesSuffix(host, KNOWN_STORY_DOMAIN_SUFFIXES)) return true;
    return STORY_PATH_HINT_RE.test(parsed.pathname);
  } catch {
    return false;
  }
}

export function classifyErrorForUi(rawMessage: string | null | undefined): UiErrorDiagnosis {
  const full = (rawMessage || "").trim();
  if (!full) {
    return { category: "system", summary: "", guidance: null, isReportable: true };
  }

  let summary = full;
  let guidance: string | null = null;
  const marker = "Hướng dẫn kiểm tra:";
  const idx = full.indexOf(marker);
  if (idx !== -1) {
    summary = full.slice(0, idx).replace(/[.\s→-]+$/, "").trim();
    guidance = full.slice(idx + marker.length).trim() || null;
  }

  const low = full.toLowerCase();

  if (
    /người dùng đã dừng|đã hủy bởi người dùng|đã dừng tiến trình/i.test(low)
  ) {
    return {
      category: "cancelled",
      summary,
      guidance: null,
      isReportable: false,
    };
  }

  if (
    /malloc of size|cannot allocate memory|không đủ ram|out of memory|ffmpeg render video thất bại|ffmpeg ghép video outro thất bại/i.test(
      low,
    )
  ) {
    const isOom = /malloc of size|cannot allocate memory|không đủ ram|out of memory/i.test(low);
    return {
      category: "resource",
      summary,
      guidance:
        guidance ??
        (isOom
          ? "Giảm số luồng song song xuống 1–2 luồng, đóng bớt ứng dụng nặng RAM (Chrome, CapCut...) rồi bấm Chạy lại."
          : "Kiểm tra lại video nguồn, cấu hình Preset/Outro và dung lượng ổ đĩa/RAM còn trống."),
      isReportable: false,
    };
  }

  if (
    guidance !== null ||
    /unsupported url|không phải link video|link bài viết\/truyện|không nằm trong danh sách ttc studio được cấp quyền|không phải ttc cms|không phải feji|kiểm tra lại tài khoản\/email hoặc mật khẩu|kiểm tra lại email hoặc mật khẩu|chưa cấu hình|chưa nhập email|chưa chọn website đích|api token sai|cannot parse data|đăng nhập .* thất bại|cookie phiên làm việc \(treeiq_session\)/i.test(
      low,
    )
  ) {
    let fallbackGuidance = guidance;
    if (!fallbackGuidance) {
      if (/treeiq_session/i.test(low)) {
        fallbackGuidance =
          "Nếu site có đuôi .feji.io, hãy vào Cài đặt CMS → đổi Loại CMS sang 'Site Feji CMS' và chọn 'Đăng nhập tài khoản (/admin)'.";
      } else if (/unsupported url/i.test(low)) {
        fallbackGuidance =
          "Có thể bạn đã dán nhầm link bài viết/truyện vào ô link video. Hãy kiểm tra lại link đầu vào.";
      } else if (/cannot parse data/i.test(low)) {
        fallbackGuidance =
          "Link Facebook Reels có thể bị xóa, để riêng tư hoặc yêu cầu đăng nhập. Hãy mở link kiểm tra hoặc bấm 'Đăng nhập Facebook' trong app rồi thử lại.";
      } else if (/không nằm trong danh sách ttc studio/i.test(low)) {
        fallbackGuidance =
          "Mở Cài đặt CMS → bấm 'Kết nối' lại để tải danh sách site được cấp quyền → chọn đúng Website đích rồi bấm Lưu.";
      } else if (/mật khẩu|api token/i.test(low)) {
        fallbackGuidance =
          "Mở Cài đặt CMS → kiểm tra lại URL (bắt đầu bằng https://), Tài khoản/Email, Mật khẩu hoặc API Token rồi bấm 'Kết nối' thử.";
      }
    }
    return {
      category: "user_input",
      summary,
      guidance: fallbackGuidance,
      isReportable: false,
    };
  }

  if (
    /http 502|http 503|http 504|http 429|readtimeout|connecttimeout|connecterror|lỗi mạng \/ timeout|không kết nối được tới/i.test(
      low,
    )
  ) {
    return {
      category: "transient",
      summary,
      guidance:
        guidance ??
        "Máy chủ đích hoặc mạng đang bận/chậm tạm thời (hệ thống đã tự thử lại). Vui lòng chờ 1–2 phút rồi bấm Chạy lại.",
      isReportable: true,
    };
  }

  return {
    category: "system",
    summary,
    guidance,
    isReportable: true,
  };
}
