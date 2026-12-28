import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AppWindow,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  Film,
  Heart,
  Loader2,
  X,
} from "lucide-react";
import type { AutoReelsLogEntry } from "../types";

interface ReelsPreviewModalProps {
  items: AutoReelsLogEntry[];
  currentIndex: number;
  isCurrentChecked: boolean;
  onChangeIndex: (nextIndex: number) => void;
  onToggleCheck: (rowId: string) => void;
  onCopyUrl: (row: AutoReelsLogEntry) => void;
  onClose: () => void;
}

type EmbedSpec =
  | {
      kind: "iframe";
      platform: string;
      embedUrl: string;
      isFacebookShareShortlink?: boolean;
      supportsTextToggle?: boolean;
    }
  | {
      kind: "video";
      platform: string;
      src: string;
    }
  | {
      kind: "unsupported";
      platform: string;
      reason: string;
    };

function buildEmbedSpec(rawUrl: string, showFacebookText: boolean): EmbedSpec {
  const trimmed = (rawUrl || "").trim();
  if (!trimmed) {
    return {
      kind: "unsupported",
      platform: "Không xác định",
      reason: "Đường dẫn Reels bị trống.",
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return {
      kind: "unsupported",
      platform: "Link không hợp lệ",
      reason: "URL không đúng định dạng http/https.",
    };
  }

  const host = parsed.hostname.toLowerCase();
  const path = parsed.pathname;

  // Direct video file
  if (/\.(mp4|webm|mov|m4v)(\?.*)?$/i.test(path)) {
    return { kind: "video", platform: "Video trực tiếp", src: trimmed };
  }

  // Facebook Reels / Watch / Video / Share
  if (
    host === "facebook.com" ||
    host.endsWith(".facebook.com") ||
    host === "fb.watch" ||
    host.endsWith(".fb.watch")
  ) {
    const isShareShortlink =
      /\/share\/(r|v|p)\//i.test(path) || host === "fb.watch" || host.endsWith(".fb.watch");
    let canonical = trimmed;
    // Normalize mobile/web subdomains to www.facebook.com for Facebook's official video plugin
    if (host.endsWith(".facebook.com") || host === "facebook.com") {
      try {
        const u = new URL(trimmed);
        u.hostname = "www.facebook.com";
        canonical = u.toString();
      } catch {
        canonical = trimmed;
      }
    }
    const qs = new URLSearchParams({
      href: canonical,
      show_text: showFacebookText ? "true" : "false",
      width: "380",
      t: "0",
    });
    return {
      kind: "iframe",
      platform: "Facebook Reels",
      embedUrl: `https://www.facebook.com/plugins/video.php?${qs.toString()}`,
      isFacebookShareShortlink: isShareShortlink,
      supportsTextToggle: true,
    };
  }

  // Instagram Reels / Post
  if (host === "instagram.com" || host.endsWith(".instagram.com")) {
    const match = path.match(/\/(reel|reels|p)\/([A-Za-z0-9_-]+)/i);
    if (match) {
      const code = match[2];
      return {
        kind: "iframe",
        platform: "Instagram Reels",
        embedUrl: showFacebookText
          ? `https://www.instagram.com/reel/${code}/embed/captioned/`
          : `https://www.instagram.com/reel/${code}/embed/`,
        supportsTextToggle: true,
      };
    }
  }

  // TikTok Video
  if (host === "tiktok.com" || host.endsWith(".tiktok.com")) {
    const match = path.match(/\/video\/(\d+)/i);
    if (match) {
      return {
        kind: "iframe",
        platform: "TikTok",
        embedUrl: `https://www.tiktok.com/embed/v2/${match[1]}`,
      };
    }
  }

  // YouTube Shorts / Watch
  if (
    host === "youtube.com" ||
    host.endsWith(".youtube.com") ||
    host === "youtu.be"
  ) {
    let vid = "";
    if (host === "youtu.be") {
      vid = path.replace(/^\/+/, "").split("/")[0] || "";
    } else if (/^\/shorts\//i.test(path)) {
      vid = path.replace(/^\/shorts\//i, "").split("/")[0] || "";
    } else {
      vid = parsed.searchParams.get("v") || "";
    }
    if (vid) {
      return {
        kind: "iframe",
        platform: "YouTube Shorts",
        embedUrl: `https://www.youtube.com/embed/${encodeURIComponent(vid)}?autoplay=1`,
      };
    }
  }

  return {
    kind: "unsupported",
    platform: host,
    reason: "Nền tảng này không hỗ trợ nhúng trực tiếp trong khung iframe.",
  };
}

function openFloatingMiniPopup(url: string) {
  const width = 460;
  const height = 820;
  const left = Math.max(0, Math.round(window.screenX + (window.outerWidth - width) / 2));
  const top = Math.max(0, Math.round(window.screenY + (window.outerHeight - height) / 2));
  window.open(
    url,
    "anhtonton_reels_mini_popup",
    `popup=yes,width=${width},height=${height},left=${left},top=${top},resizable=yes,scrollbars=yes`,
  );
}

export function ReelsPreviewModal({
  items,
  currentIndex,
  isCurrentChecked,
  onChangeIndex,
  onToggleCheck,
  onCopyUrl,
  onClose,
}: ReelsPreviewModalProps) {
  const current = items[currentIndex];
  // Default ON so Facebook/Instagram embed shows likes, comments, shares, views & caption
  const [showEngagement, setShowEngagement] = useState(true);
  const [iframeLoaded, setIframeLoaded] = useState(false);
  const [copiedLocal, setCopiedLocal] = useState(false);

  const spec = useMemo(
    () => buildEmbedSpec(current?.reels_url ?? "", showEngagement),
    [current?.reels_url, showEngagement],
  );

  // Reset loading spinner when switching reel or toggling engagement view
  useEffect(() => {
    setIframeLoaded(false);
  }, [current?.row_id, showEngagement]);

  // Keyboard shortcuts: Esc to close, Left/Right arrows to navigate
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      } else if (e.key === "ArrowLeft" && currentIndex > 0) {
        onChangeIndex(currentIndex - 1);
      } else if (e.key === "ArrowRight" && currentIndex < items.length - 1) {
        onChangeIndex(currentIndex + 1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [currentIndex, items.length, onChangeIndex, onClose]);

  if (!current) return null;

  const canPrev = currentIndex > 0;
  const canNext = currentIndex < items.length - 1;

  const handleCopy = () => {
    onCopyUrl(current);
    setCopiedLocal(true);
    window.setTimeout(() => setCopiedLocal(false), 1600);
  };

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-3 backdrop-blur-sm sm:p-5"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[95vh] w-full max-w-[500px] flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl"
      >
        {/* Modal Header */}
        <div className="flex items-center justify-between gap-2 border-b border-zinc-800 px-4 py-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <Film className="h-4 w-4 shrink-0 text-indigo-400" />
              <span className="truncate text-sm font-semibold text-white">
                Preview Reels ({currentIndex + 1}/{items.length})
              </span>
              <span className="shrink-0 rounded-md border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 text-[10px] font-medium text-zinc-300">
                {spec.platform}
              </span>
            </div>
            <div className="mt-0.5 truncate text-[11px] text-zinc-400">
              {current.user_name || current.device_name || current.machine_id}
              {current.timestamp_vn ? ` · ${current.timestamp_vn}` : ""}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              disabled={!canPrev}
              onClick={() => onChangeIndex(currentIndex - 1)}
              title="Reels trước (←)"
              className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              disabled={!canNext}
              onClick={() => onChangeIndex(currentIndex + 1)}
              title="Reels tiếp theo (→)"
              className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={onClose}
              title="Đóng (Esc)"
              className="ml-1 rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Video Preview Frame */}
        <div className="relative flex flex-1 flex-col items-center overflow-y-auto bg-black/90 p-3">
          {spec.kind === "iframe" ? (
            <div className="relative flex w-full max-w-[400px] flex-col items-center">
              <div
                className={`relative w-full overflow-hidden rounded-xl border border-zinc-800 ${
                  showEngagement && spec.supportsTextToggle
                    ? "max-h-[72vh] overflow-y-auto bg-white"
                    : "aspect-[9/16] max-h-[68vh] bg-zinc-950"
                }`}
              >
                {!iframeLoaded && (
                  <div className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-zinc-950/90 text-xs text-zinc-400">
                    <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
                    <span>Đang tải {spec.platform} &amp; lượt tương tác...</span>
                  </div>
                )}
                <iframe
                  key={`${current.row_id}-${showEngagement ? "eng" : "vid"}`}
                  src={spec.embedUrl}
                  title={`Preview ${current.reels_url}`}
                  onLoad={() => setIframeLoaded(true)}
                  allow="autoplay; clipboard-write; encrypted-media; picture-in-picture; web-share"
                  allowFullScreen
                  scrolling={showEngagement && spec.supportsTextToggle ? "yes" : "no"}
                  className={
                    showEngagement && spec.supportsTextToggle
                      ? "block h-[760px] w-full border-0 bg-white"
                      : "h-full w-full border-0 bg-black"
                  }
                />
              </div>

              {spec.isFacebookShareShortlink && (
                <div className="mt-2.5 flex w-full items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
                  <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                  <span>
                    Link rút gọn Facebook (<code className="text-amber-100">/share/r/</code> hoặc{" "}
                    <code className="text-amber-100">fb.watch</code>) đôi khi bị Facebook hạn chế nhúng iframe. Nếu khung đen hoặc không hiện số view, bấm <strong>Popup nhỏ</strong> bên dưới.
                  </span>
                </div>
              )}
              {showEngagement && spec.supportsTextToggle && !spec.isFacebookShareShortlink && (
                <p className="mt-2 text-center text-[10px] text-zinc-500">
                  Cuộn nhẹ trong khung để xem đầy đủ Thích / Bình luận / Chia sẻ / Lượt xem (hoặc bấm <strong>Popup nhỏ</strong> để xem giao diện gốc).
                </p>
              )}
            </div>
          ) : spec.kind === "video" ? (
            <video
              key={current.row_id}
              src={spec.src}
              controls
              autoPlay
              playsInline
              className="max-h-[66vh] w-full max-w-[360px] rounded-xl border border-zinc-800 bg-black"
            />
          ) : (
            <div className="flex max-w-xs flex-col items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900/70 p-6 text-center text-xs text-zinc-300">
              <AlertCircle className="h-7 w-7 text-amber-400" />
              <div className="font-medium text-white">Không thể nhúng trực tiếp link này</div>
              <p className="text-[11px] text-zinc-400">{spec.reason}</p>
              <button
                type="button"
                onClick={() => openFloatingMiniPopup(current.reels_url)}
                className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
              >
                <AppWindow className="h-3.5 w-3.5" />
                Mở cửa sổ Popup nhỏ
              </button>
            </div>
          )}
        </div>

        {/* Footer Controls */}
        <div className="space-y-2.5 border-t border-zinc-800 bg-zinc-950 px-4 py-3 text-xs">
          <div
            className="truncate rounded-lg border border-zinc-800/80 bg-zinc-900/60 px-2.5 py-1.5 font-mono text-[11px] text-zinc-300"
            title={current.reels_url}
          >
            {current.reels_url}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-[11px] text-zinc-200 hover:border-zinc-700">
                <input
                  type="checkbox"
                  checked={isCurrentChecked}
                  onChange={() => onToggleCheck(current.row_id)}
                  className="accent-emerald-500"
                />
                Chọn dòng này
              </label>

              {spec.kind === "iframe" && spec.supportsTextToggle && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-rose-500/35 bg-rose-500/10 px-2.5 py-1 text-[11px] text-rose-200 hover:bg-rose-500/20">
                  <input
                    type="checkbox"
                    checked={showEngagement}
                    onChange={(e) => setShowEngagement(e.target.checked)}
                    className="accent-rose-500"
                  />
                  <Heart className="h-3 w-3 text-rose-400" />
                  Hiện tương tác &amp; caption
                </label>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={handleCopy}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                  copiedLocal
                    ? "border-emerald-500/50 bg-emerald-500/20 text-emerald-200"
                    : "border-zinc-700 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
                }`}
              >
                {copiedLocal ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                {copiedLocal ? "Đã copy" : "Copy"}
              </button>

              <button
                type="button"
                onClick={() => openFloatingMiniPopup(current.reels_url)}
                title="Mở cửa sổ Popup nhỏ (không mở tab mới) nếu Facebook chặn nhúng iframe"
                className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
              >
                <AppWindow className="h-3 w-3" />
                Popup nhỏ
              </button>

              <a
                href={current.reels_url}
                target="_blank"
                rel="noopener noreferrer"
                title="Mở trong tab trình duyệt mới"
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
              >
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
