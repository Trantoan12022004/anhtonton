import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Flag, X } from "lucide-react";
import { createStorySiteIssue } from "./api";
import type {
  StorySiteIssue,
  StorySiteIssueType,
  StorySiteSourceMode,
} from "./types";

export interface ReportSiteIssueDefaults {
  url?: string;
  issue_type?: StorySiteIssueType;
  source_mode?: StorySiteSourceMode;
  story_id?: number | null;
  auto_item_id?: number | null;
  story_title?: string | null;
  parser_used?: string | null;
  scraped_chapters?: number | null;
  error_message?: string | null;
  lockUrl?: boolean;
}

interface ReportSiteIssueModalProps {
  defaults: ReportSiteIssueDefaults;
  onClose: () => void;
  onReported?: (issue: StorySiteIssue) => void;
}

export function ReportSiteIssueModal({
  defaults,
  onClose,
  onReported,
}: ReportSiteIssueModalProps) {
  const queryClient = useQueryClient();
  const [url, setUrl] = useState(defaults.url ?? "");
  const [issueType, setIssueType] = useState<StorySiteIssueType>(
    defaults.issue_type ?? "missing_chapters",
  );
  const [sourceMode, setSourceMode] = useState<StorySiteSourceMode>(
    defaults.source_mode ?? "manual",
  );
  const [scrapedChapters, setScrapedChapters] = useState(
    defaults.scraped_chapters !== undefined && defaults.scraped_chapters !== null
      ? String(defaults.scraped_chapters)
      : "",
  );
  const [expectedChapters, setExpectedChapters] = useState("");
  const [userNote, setUserNote] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const reportMutation = useMutation({
    mutationFn: createStorySiteIssue,
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ["story-site-issues"] });
      onReported?.(created);
      onClose();
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    const cleanedUrl = url.trim();
    if (!cleanedUrl) {
      setErrorMsg("Vui lòng nhập link trang nguồn cần báo lỗi.");
      return;
    }

    const parsedScraped =
      scrapedChapters.trim() !== "" && !Number.isNaN(Number(scrapedChapters))
        ? Math.max(0, Math.floor(Number(scrapedChapters)))
        : null;
    const parsedExpected =
      expectedChapters.trim() !== "" && !Number.isNaN(Number(expectedChapters))
        ? Math.max(1, Math.floor(Number(expectedChapters)))
        : null;

    reportMutation.mutate({
      url: cleanedUrl,
      issue_type: issueType,
      source_mode: sourceMode,
      story_id: defaults.story_id ?? null,
      auto_item_id: defaults.auto_item_id ?? null,
      story_title: defaults.story_title ?? null,
      parser_used: defaults.parser_used ?? null,
      scraped_chapters: parsedScraped,
      expected_chapters: parsedExpected,
      error_message: defaults.error_message ?? null,
      user_note: userNote.trim() || null,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Flag className="h-4 w-4 text-amber-400" />
            <h3 className="text-sm font-semibold text-white">
              Báo lỗi site / Cào thiếu chương
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="space-y-4 p-5 text-xs">
          {errorMsg && (
            <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-200">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400" />
              <span>{errorMsg}</span>
            </div>
          )}

          {defaults.story_title && (
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-2">
              <div className="text-[10px] uppercase tracking-wider text-zinc-500">
                Truyện đang báo cáo
              </div>
              <div className="mt-0.5 font-medium text-zinc-100">{defaults.story_title}</div>
              {defaults.parser_used && (
                <div className="mt-0.5 text-[10px] text-zinc-400">
                  Parser đã dùng: <code className="text-indigo-300">{defaults.parser_used}</code>
                </div>
              )}
            </div>
          )}

          <div>
            <label className="block text-[11px] font-medium text-zinc-300">
              Link mẫu của site nguồn <span className="text-rose-400">*</span>
            </label>
            <input
              type="url"
              required
              value={url}
              readOnly={Boolean(defaults.lockUrl && defaults.url)}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://example.com/story/chapter-1"
              className={`mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 font-mono text-[11px] text-white placeholder:text-zinc-500 focus:border-amber-500 focus:outline-none ${
                defaults.lockUrl && defaults.url ? "opacity-80" : ""
              }`}
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-[11px] font-medium text-zinc-300">
                Loại vấn đề
              </label>
              <select
                value={issueType}
                onChange={(e) => setIssueType(e.target.value as StorySiteIssueType)}
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-2 text-xs text-white focus:border-amber-500 focus:outline-none"
              >
                <option value="missing_chapters">Cào thiếu chương</option>
                <option value="scrape_error">Lỗi không cào được</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-medium text-zinc-300">
                Nguồn phát hiện
              </label>
              <select
                value={sourceMode}
                onChange={(e) => setSourceMode(e.target.value as StorySiteSourceMode)}
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-2 text-xs text-white focus:border-amber-500 focus:outline-none"
              >
                <option value="manual">Cào tay</option>
                <option value="auto">Cào tự động (Auto Reels)</option>
              </select>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-[11px] font-medium text-zinc-300">
                Số chương cào được
              </label>
              <input
                type="number"
                min={0}
                value={scrapedChapters}
                onChange={(e) => setScrapedChapters(e.target.value)}
                placeholder="VD: 3"
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white focus:border-amber-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-[11px] font-medium text-zinc-300">
                Số chương thực tế trên web (tùy chọn)
              </label>
              <input
                type="number"
                min={1}
                value={expectedChapters}
                onChange={(e) => setExpectedChapters(e.target.value)}
                placeholder="VD: 12"
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white focus:border-amber-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-medium text-zinc-300">
              Ghi chú để sau này update code parser
            </label>
            <textarea
              rows={3}
              value={userNote}
              onChange={(e) => setUserNote(e.target.value)}
              placeholder="VD: Chỉ lấy được chương 1-3, nút Next sang chương 4 bị đổi HTML / load bằng JS..."
              className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white placeholder:text-zinc-500 focus:border-amber-500 focus:outline-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-zinc-800 pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={reportMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              <Flag className="h-3.5 w-3.5" />
              {reportMutation.isPending ? "Đang lưu..." : "Lưu vào danh sách cần update"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
