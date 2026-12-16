import { useMemo, useState } from "react";
import { Check, Copy, Download, FileText, X } from "lucide-react";
import type { AnalyticsPageSummary } from "../types";
import { copyTextToClipboard } from "./ManualPostButton";

export type PageExportFormat = "names_only" | "name_id" | "name_url" | "name_views";

interface ExportPageNamesModalProps {
  open: boolean;
  pages: AnalyticsPageSummary[];
  onClose: () => void;
}

const FORMAT_OPTIONS: Array<{ id: PageExportFormat; label: string }> = [
  { id: "names_only", label: "Chỉ tên Page" },
  { id: "name_id", label: "Tên Page | Page ID" },
  { id: "name_url", label: "Tên Page | Link Fanpage" },
  { id: "name_views", label: "Tên Page | Tổng View" },
];

export function ExportPageNamesModal({ open, pages, onClose }: ExportPageNamesModalProps) {
  const [format, setFormat] = useState<PageExportFormat>("names_only");
  const [copied, setCopied] = useState(false);

  const outputText = useMemo(() => {
    return pages
      .map((p) => {
        if (format === "name_id") return `${p.name} | ${p.fb_page_id}`;
        if (format === "name_url") return `${p.name} | ${p.page_url}`;
        if (format === "name_views") return `${p.name} | ${p.total_reel_views.toLocaleString("vi-VN")} views`;
        return p.name;
      })
      .join("\n");
  }, [pages, format]);

  if (!open || pages.length === 0) return null;

  const handleCopy = async () => {
    const ok = await copyTextToClipboard(outputText);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    }
  };

  const handleDownloadTxt = () => {
    const now = new Date();
    const stamp = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, "0")}${String(
      now.getDate(),
    ).padStart(2, "0")}-${String(now.getHours()).padStart(2, "0")}${String(
      now.getMinutes(),
    ).padStart(2, "0")}`;
    const blob = new Blob([outputText], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `danh-sach-fanpage-${stamp}.txt`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-500/15 text-indigo-400">
              <FileText className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white">
                Xuất danh sách {pages.length} Fanpage đã chọn
              </h3>
              <p className="text-[11px] text-zinc-400">
                Giữ nguyên thứ tự sắp xếp hiện tại trên bảng · mỗi dòng 1 Fanpage
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-white"
            title="Đóng"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="space-y-3 px-5 py-4">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-zinc-400">Định dạng:</span>
            {FORMAT_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => {
                  setFormat(opt.id);
                  setCopied(false);
                }}
                className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                  format === opt.id
                    ? "border-indigo-500/60 bg-indigo-500/15 text-indigo-200"
                    : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <textarea
            readOnly
            value={outputText}
            rows={Math.min(14, Math.max(5, pages.length + 1))}
            onFocus={(e) => e.currentTarget.select()}
            className="w-full rounded-xl border border-zinc-800 bg-zinc-900/70 p-3 font-mono text-xs leading-relaxed text-zinc-100 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-800 px-5 py-3.5">
          <span className="text-[11px] text-zinc-500">Tổng cộng: {pages.length} dòng</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleDownloadTxt}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
            >
              <Download className="h-3.5 w-3.5" />
              Tải file .txt
            </button>
            <button
              type="button"
              onClick={() => void handleCopy()}
              className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-xs font-semibold text-white transition ${
                copied ? "bg-emerald-600 hover:bg-emerald-500" : "bg-indigo-600 hover:bg-indigo-500"
              }`}
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5" />
                  Đã copy {pages.length} dòng!
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  Copy tất cả
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
