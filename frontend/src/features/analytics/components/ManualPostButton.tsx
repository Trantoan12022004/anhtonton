import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Copy, SquarePen } from "lucide-react";
import { openUrlInApp } from "./StatusBadge";

export type ManualPostMode = "reels_composer" | "composer" | "page_home";

const STORAGE_KEY = "anhtonton_manual_post_mode";
const SYNC_EVENT = "anhtonton:manual-post-mode-changed";

export const MANUAL_POST_MODES: Array<{
  id: ManualPostMode;
  label: string;
  shortLabel: string;
  description: string;
}> = [
  {
    id: "reels_composer",
    label: "Meta Business Suite — Đăng Reels",
    shortLabel: "Đăng Reels",
    description: "Mở thẳng trình đăng Reels của Page trên Meta Business Suite",
  },
  {
    id: "composer",
    label: "Meta Business Suite — Tạo bài viết",
    shortLabel: "Tạo bài viết",
    description: "Mở trình tạo bài viết chung (ảnh/video/Reels) trên Meta Business Suite",
  },
  {
    id: "page_home",
    label: "Trang chủ Facebook Fanpage",
    shortLabel: "Trang chủ Page",
    description: "Mở trực tiếp trang chính Fanpage trên facebook.com",
  },
];

export function getSavedManualPostMode(): ManualPostMode {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === "reels_composer" || raw === "composer" || raw === "page_home") {
      return raw;
    }
  } catch {
    // ignore storage errors
  }
  return "reels_composer";
}

export function saveManualPostMode(mode: ManualPostMode): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, mode);
    window.dispatchEvent(new Event(SYNC_EVENT));
  } catch {
    // ignore storage errors
  }
}

export function buildManualPostUrl(fbPageId: string, mode: ManualPostMode): string {
  const cleanId = encodeURIComponent(fbPageId.trim());
  if (mode === "composer") {
    return `https://business.facebook.com/latest/composer?asset_id=${cleanId}`;
  }
  if (mode === "page_home") {
    return `https://www.facebook.com/${cleanId}`;
  }
  return `https://business.facebook.com/latest/reels_composer?asset_id=${cleanId}`;
}

export function openManualPostPage(
  fbPageId: string,
  pageName: string,
  mode?: ManualPostMode,
): void {
  const effectiveMode = mode ?? getSavedManualPostMode();
  const meta = MANUAL_POST_MODES.find((m) => m.id === effectiveMode) ?? MANUAL_POST_MODES[0];
  const url = buildManualPostUrl(fbPageId, effectiveMode);
  void openUrlInApp(url, `${meta.shortLabel} — ${pageName}`);
}

export function useManualPostMode(): [ManualPostMode, (next: ManualPostMode) => void] {
  const [mode, setMode] = useState<ManualPostMode>(() => getSavedManualPostMode());

  useEffect(() => {
    const onSync = () => setMode(getSavedManualPostMode());
    window.addEventListener(SYNC_EVENT, onSync);
    window.addEventListener("storage", onSync);
    return () => {
      window.removeEventListener(SYNC_EVENT, onSync);
      window.removeEventListener("storage", onSync);
    };
  }, []);

  const updateMode = (next: ManualPostMode) => {
    setMode(next);
    saveManualPostMode(next);
  };

  return [mode, updateMode];
}

interface ManualPostButtonProps {
  fbPageId: string;
  pageName: string;
  showLabel?: boolean;
  size?: "xs" | "sm";
}

export function ManualPostButton({
  fbPageId,
  pageName,
  showLabel = false,
  size = "sm",
}: ManualPostButtonProps) {
  const [mode, setMode] = useManualPostMode();
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuPos, setMenuPos] = useState<{ top: number; left: number; openUp: boolean } | null>(
    null,
  );
  const containerRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onClickOutside = (ev: MouseEvent) => {
      const target = ev.target as Node;
      if (
        containerRef.current &&
        !containerRef.current.contains(target) &&
        (!menuRef.current || !menuRef.current.contains(target))
      ) {
        setMenuOpen(false);
      }
    };
    const onScrollOrResize = () => setMenuOpen(false);
    document.addEventListener("mousedown", onClickOutside);
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    return () => {
      document.removeEventListener("mousedown", onClickOutside);
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
    };
  }, [menuOpen]);

  const toggleMenu = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (menuOpen) {
      setMenuOpen(false);
      return;
    }
    const rect = containerRef.current?.getBoundingClientRect();
    if (rect) {
      const menuWidth = 264;
      const estimatedHeight = 200;
      const openUp = window.innerHeight - rect.bottom < estimatedHeight && rect.top > estimatedHeight;
      const left = Math.max(8, Math.min(window.innerWidth - menuWidth - 8, rect.right - menuWidth));
      const top = openUp ? rect.top - 6 : rect.bottom + 6;
      setMenuPos({ top, left, openUp });
    }
    setMenuOpen(true);
  };

  const currentMeta = MANUAL_POST_MODES.find((m) => m.id === mode) ?? MANUAL_POST_MODES[0];
  const padMain = size === "xs" ? "px-1.5 py-1 text-[10px]" : "px-2 py-1.5 text-xs";
  const padCaret = size === "xs" ? "px-1 py-1" : "px-1.5 py-1.5";
  const iconCls = size === "xs" ? "h-3 w-3" : "h-3.5 w-3.5";

  return (
    <div
      ref={containerRef}
      className="relative inline-flex items-stretch"
      onClick={(e) => e.stopPropagation()}
    >
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          openManualPostPage(fbPageId, pageName, mode);
        }}
        title={`Mở trang đăng thủ công (${currentMeta.label}) trong cửa sổ Chromium của app`}
        className={`inline-flex items-center gap-1 rounded-l-lg border border-sky-500/40 bg-sky-500/10 font-medium text-sky-300 hover:bg-sky-500/20 ${padMain}`}
      >
        <SquarePen className={iconCls} />
        {showLabel && <span>Đăng thủ công</span>}
      </button>
      <button
        type="button"
        onClick={toggleMenu}
        title="Đổi & lưu chế độ mở trang đăng thủ công mặc định"
        className={`inline-flex items-center rounded-r-lg border border-l-0 border-sky-500/40 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20 ${padCaret}`}
      >
        <ChevronDown className="h-3 w-3" />
      </button>

      {menuOpen && menuPos && (
        <div
          ref={menuRef}
          style={{
            position: "fixed",
            top: menuPos.top,
            left: menuPos.left,
            transform: menuPos.openUp ? "translateY(-100%)" : undefined,
          }}
          className="z-[90] w-[264px] rounded-xl border border-zinc-700 bg-zinc-950 p-1.5 text-left shadow-2xl"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            Chọn &amp; lưu chế độ mặc định
          </div>
          {MANUAL_POST_MODES.map((opt) => {
            const active = opt.id === mode;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setMode(opt.id);
                  setMenuOpen(false);
                  openManualPostPage(fbPageId, pageName, opt.id);
                }}
                className={`flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition ${
                  active
                    ? "bg-sky-500/15 text-sky-200"
                    : "text-zinc-300 hover:bg-zinc-900 hover:text-white"
                }`}
              >
                <span className="mt-0.5 flex h-3.5 w-3.5 shrink-0 items-center justify-center">
                  {active && <Check className="h-3.5 w-3.5 text-sky-400" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{opt.label}</span>
                  <span className="block text-[10px] text-zinc-500">{opt.description}</span>
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallback below
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export function CopyPageNameButton({
  pageName,
  size = "xs",
}: {
  pageName: string;
  size?: "xs" | "sm";
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    const ok = await copyTextToClipboard(pageName);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }
  };

  return (
    <button
      type="button"
      onClick={(e) => void handleCopy(e)}
      title={copied ? "Đã copy tên Page!" : `Copy tên Page "${pageName}"`}
      className={`inline-flex shrink-0 items-center justify-center rounded border transition ${
        size === "xs" ? "p-1" : "p-1.5"
      } ${
        copied
          ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
          : "border-zinc-800 bg-zinc-900/80 text-zinc-400 hover:border-zinc-700 hover:bg-zinc-800 hover:text-zinc-100"
      }`}
    >
      {copied ? (
        <Check className={size === "xs" ? "h-3 w-3" : "h-3.5 w-3.5"} />
      ) : (
        <Copy className={size === "xs" ? "h-3 w-3" : "h-3.5 w-3.5"} />
      )}
    </button>
  );
}
