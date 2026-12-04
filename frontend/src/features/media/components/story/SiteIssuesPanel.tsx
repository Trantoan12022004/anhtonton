import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Flag,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Trash2,
  Wrench,
} from "lucide-react";
import {
  deleteStorySiteIssue,
  fetchStorySiteIssues,
  updateStorySiteIssue,
} from "./api";
import { ReportSiteIssueModal } from "./ReportSiteIssueModal";
import type { StorySiteIssue } from "./types";

interface SiteIssuesPanelProps {
  onRetryUrl?: (url: string) => void;
  onNotice?: (tone: "ok" | "warn" | "error", text: string) => void;
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("vi-VN", {
      hour12: false,
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function openUrlInApp(url: string, title: string) {
  if (window.desktopApi) {
    void window.desktopApi.openInAppBrowser(url, { title, width: 1120, height: 780 });
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

export function SiteIssuesPanel({ onRetryUrl, onNotice }: SiteIssuesPanelProps) {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<"unfixed" | "fixed" | "all">("unfixed");
  const [typeFilter, setTypeFilter] = useState<"" | "scrape_error" | "missing_chapters">("");
  const [sourceFilter, setSourceFilter] = useState<"" | "manual" | "auto">("");
  const [searchText, setSearchText] = useState("");
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [addModalOpen, setAddModalOpen] = useState(false);

  // Inline edit fix_note
  const [editingNoteId, setEditingNoteId] = useState<number | null>(null);
  const [fixNoteDraft, setFixNoteDraft] = useState("");

  const issuesQuery = useQuery({
    queryKey: ["story-site-issues", statusFilter, typeFilter, sourceFilter, searchText],
    queryFn: () =>
      fetchStorySiteIssues({
        status: statusFilter,
        issue_type: typeFilter,
        source_mode: sourceFilter,
        q: searchText,
      }),
    refetchInterval: 15000,
  });

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["story-site-issues"] });
  };

  const toggleFixMutation = useMutation({
    mutationFn: ({ id, isFixed, fixNote }: { id: number; isFixed?: boolean; fixNote?: string }) =>
      updateStorySiteIssue(id, {
        ...(isFixed !== undefined ? { is_fixed: isFixed } : {}),
        ...(fixNote !== undefined ? { fix_note: fixNote } : {}),
      }),
    onSuccess: (updated) => {
      invalidateAll();
      if (editingNoteId === updated.id) {
        setEditingNoteId(null);
      }
      onNotice?.(
        "ok",
        updated.is_fixed
          ? `Đã đánh dấu fix update cho site ${updated.domain}.`
          : `Đã chuyển site ${updated.domain} về trạng thái chưa fix.`,
      );
    },
    onError: (err: Error) => onNotice?.("error", err.message),
  });

  const deleteMutation = useMutation({
    mutationFn: deleteStorySiteIssue,
    onSuccess: () => {
      invalidateAll();
      onNotice?.("warn", "Đã xóa mục báo lỗi site.");
    },
    onError: (err: Error) => onNotice?.("error", err.message),
  });

  const handleCopyUrl = async (issue: StorySiteIssue) => {
    try {
      await navigator.clipboard.writeText(issue.sample_url);
      setCopiedId(issue.id);
      window.setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // ignore
    }
  };

  const stats = issuesQuery.data?.stats ?? {
    total: 0,
    unfixed: 0,
    fixed: 0,
    scrape_error_unfixed: 0,
    missing_chapters_unfixed: 0,
  };
  const items = issuesQuery.data?.items ?? [];

  return (
    <div className="space-y-4">
      {/* Stats Strip */}
      <div className="grid gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
          <div className="text-[11px] text-rose-300">Cần update code (Chưa fix)</div>
          <div className="mt-1 text-xl font-bold text-white">{stats.unfixed}</div>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
          <div className="text-[11px] text-zinc-400">Lỗi không cào được (Chưa fix)</div>
          <div className="mt-1 text-xl font-bold text-rose-300">{stats.scrape_error_unfixed}</div>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
          <div className="text-[11px] text-zinc-400">Cào thiếu chương (Chưa fix)</div>
          <div className="mt-1 text-xl font-bold text-amber-300">
            {stats.missing_chapters_unfixed}
          </div>
        </div>
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3">
          <div className="text-[11px] text-emerald-300">Đã fix update</div>
          <div className="mt-1 text-xl font-bold text-emerald-200">{stats.fixed}</div>
        </div>
      </div>

      {/* Filter & Actions Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
        <div className="flex flex-wrap items-center gap-2">
          {/* Status segmented */}
          <div className="inline-flex rounded-lg border border-zinc-800 bg-zinc-950 p-0.5 text-xs">
            {(
              [
                { id: "unfixed", label: `Chưa fix (${stats.unfixed})` },
                { id: "fixed", label: `Đã fix (${stats.fixed})` },
                { id: "all", label: `Tất cả (${stats.total})` },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setStatusFilter(tab.id)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  statusFilter === tab.id
                    ? "bg-indigo-600 text-white"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <select
            value={typeFilter}
            onChange={(e) =>
              setTypeFilter(e.target.value as "" | "scrape_error" | "missing_chapters")
            }
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="">Mọi loại lỗi</option>
            <option value="scrape_error">Lỗi không cào được</option>
            <option value="missing_chapters">Cào thiếu chương</option>
          </select>

          <select
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as "" | "manual" | "auto")}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="">Mọi nguồn cào</option>
            <option value="manual">Cào tay</option>
            <option value="auto">Cào tự động (Auto Reels)</option>
          </select>

          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder="Tìm domain, URL, lỗi..."
              className="w-48 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-2.5 text-xs text-white placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void issuesQuery.refetch()}
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${issuesQuery.isFetching ? "animate-spin" : ""}`} />
            Làm mới
          </button>
          <button
            type="button"
            onClick={() => setAddModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500"
          >
            <Plus className="h-3.5 w-3.5" />
            Thêm báo lỗi thủ công
          </button>
        </div>
      </div>

      {/* Issues List */}
      {issuesQuery.isLoading ? (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-10 text-center text-xs text-zinc-400">
          Đang tải danh sách site lỗi...
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-800 bg-zinc-900/30 p-12 text-center text-xs text-zinc-500">
          <Wrench className="mx-auto mb-2 h-7 w-7 text-zinc-600" />
          {statusFilter === "unfixed"
            ? "Tuyệt vời! Hiện không có site nào chưa fix theo bộ lọc này."
            : "Không có mục báo lỗi site nào khớp với bộ lọc hiện tại."}
        </div>
      ) : (
        <div className="space-y-2.5">
          {items.map((issue) => {
            const isMissing = issue.issue_type === "missing_chapters";
            const isAuto = issue.source_mode === "auto";
            const isEditingNote = editingNoteId === issue.id;

            return (
              <div
                key={issue.id}
                className={`rounded-xl border p-3.5 text-xs transition ${
                  issue.is_fixed
                    ? "border-emerald-500/30 bg-emerald-950/15"
                    : isMissing
                      ? "border-amber-500/35 bg-zinc-900/70"
                      : "border-rose-500/35 bg-zinc-900/70"
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  {/* Left: Checkbox + Info */}
                  <div className="flex min-w-0 flex-1 items-start gap-3">
                    {/* Fix Checkbox */}
                    <label
                      className={`mt-0.5 flex shrink-0 cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition ${
                        issue.is_fixed
                          ? "border-emerald-500/50 bg-emerald-500/20 text-emerald-200"
                          : "border-zinc-700 bg-zinc-950 text-zinc-300 hover:border-emerald-500/50 hover:text-emerald-200"
                      }`}
                      title="Tích khi bạn đã cập nhật code parser cho site này"
                    >
                      <input
                        type="checkbox"
                        checked={issue.is_fixed}
                        disabled={toggleFixMutation.isPending}
                        onChange={(e) =>
                          toggleFixMutation.mutate({
                            id: issue.id,
                            isFixed: e.target.checked,
                          })
                        }
                        className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-emerald-500"
                      />
                      <span>{issue.is_fixed ? "Đã fix update" : "Chưa fix"}</span>
                    </label>

                    {/* Main Details */}
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`font-mono text-sm font-semibold ${
                            issue.is_fixed ? "text-emerald-200 line-through" : "text-white"
                          }`}
                        >
                          {issue.domain}
                        </span>

                        {/* Issue type badge */}
                        {isMissing ? (
                          <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                            <Flag className="h-2.5 w-2.5" />
                            Cào thiếu chương
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300">
                            <AlertTriangle className="h-2.5 w-2.5" />
                            Lỗi không cào được
                          </span>
                        )}

                        {/* Source mode badge */}
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            isAuto
                              ? "border border-orange-500/40 bg-orange-500/15 text-orange-300"
                              : "border border-indigo-500/40 bg-indigo-500/15 text-indigo-300"
                          }`}
                        >
                          {isAuto ? "Cào tự động" : "Cào tay"}
                        </span>

                        {issue.parser_used && (
                          <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-300">
                            parser: {issue.parser_used}
                          </span>
                        )}

                        {issue.occurrence_count > 1 && (
                          <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] font-semibold text-zinc-200">
                            ×{issue.occurrence_count} lần
                          </span>
                        )}

                        {(issue.scraped_chapters !== null || issue.expected_chapters !== null) && (
                          <span className="rounded bg-violet-500/15 px-2 py-0.5 text-[10px] font-medium text-violet-300">
                            Chương: {issue.scraped_chapters ?? "?"}
                            {issue.expected_chapters !== null
                              ? ` / thực tế ${issue.expected_chapters}`
                              : " đã cào"}
                          </span>
                        )}
                      </div>

                      {issue.story_title && (
                        <div className="text-xs font-medium text-zinc-200">
                          Truyện: {issue.story_title}
                        </div>
                      )}

                      {/* Sample URL */}
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            openUrlInApp(issue.sample_url, `Kiểm tra site lỗi — ${issue.domain}`)
                          }
                          title={issue.sample_url}
                          className="max-w-full truncate text-left font-mono text-[11px] text-sky-300 underline decoration-sky-500/40 hover:text-sky-200"
                        >
                          {issue.sample_url}
                        </button>
                      </div>

                      {/* Error message */}
                      {issue.error_message && (
                        <div className="rounded-lg border border-rose-500/30 bg-rose-950/30 px-2.5 py-1.5 text-[11px] text-rose-200">
                          <strong className="text-rose-300">Lỗi ghi nhận:</strong>{" "}
                          {issue.error_message}
                        </div>
                      )}

                      {/* User report note */}
                      {issue.user_note && (
                        <div className="rounded-lg border border-amber-500/30 bg-amber-950/25 px-2.5 py-1.5 text-[11px] text-amber-200">
                          <strong className="text-amber-300">Ghi chú report:</strong>{" "}
                          {issue.user_note}
                        </div>
                      )}

                      {/* Fix note / inline editor */}
                      {isEditingNote ? (
                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          <input
                            type="text"
                            value={fixNoteDraft}
                            onChange={(e) => setFixNoteDraft(e.target.value)}
                            placeholder="Ghi chú bản fix (VD: Đã thêm parser riêng cho domain này)..."
                            className="min-w-[240px] flex-1 rounded-lg border border-emerald-500/50 bg-zinc-950 px-2.5 py-1 text-[11px] text-white focus:outline-none"
                          />
                          <button
                            type="button"
                            onClick={() =>
                              toggleFixMutation.mutate({
                                id: issue.id,
                                fixNote: fixNoteDraft,
                              })
                            }
                            className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500"
                          >
                            Lưu ghi chú
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingNoteId(null)}
                            className="rounded-lg border border-zinc-700 px-2 py-1 text-[11px] text-zinc-400 hover:text-white"
                          >
                            Hủy
                          </button>
                        </div>
                      ) : (
                        issue.fix_note && (
                          <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-2.5 py-1.5 text-[11px] text-emerald-200">
                            <strong className="text-emerald-300">Ghi chú đã fix:</strong>{" "}
                            {issue.fix_note}
                          </div>
                        )
                      )}

                      {/* Timestamps */}
                      <div className="flex flex-wrap items-center gap-3 text-[10px] text-zinc-500">
                        <span>Gặp gần nhất: {formatDateTime(issue.last_seen_at)}</span>
                        {issue.occurrence_count > 1 && (
                          <span>Lần đầu: {formatDateTime(issue.first_seen_at)}</span>
                        )}
                        {issue.is_fixed && issue.fixed_at && (
                          <span className="inline-flex items-center gap-1 text-emerald-400">
                            <CheckCircle2 className="h-3 w-3" />
                            Đã fix lúc {formatDateTime(issue.fixed_at)}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Right Actions */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        openUrlInApp(issue.sample_url, `Kiểm tra site lỗi — ${issue.domain}`)
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-[11px] text-zinc-200 hover:bg-zinc-800"
                      title="Mở link mẫu trong cửa sổ trình duyệt nội bộ"
                    >
                      <ExternalLink className="h-3 w-3" />
                      Mở link
                    </button>

                    <button
                      type="button"
                      onClick={() => void handleCopyUrl(issue)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-[11px] text-zinc-200 hover:bg-zinc-800"
                    >
                      {copiedId === issue.id ? (
                        <Check className="h-3 w-3 text-emerald-400" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                      {copiedId === issue.id ? "Đã copy" : "Copy"}
                    </button>

                    {onRetryUrl && (
                      <button
                        type="button"
                        onClick={() => onRetryUrl(issue.sample_url)}
                        className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-600/20 px-2.5 py-1.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-600/35"
                        title="Đưa link này sang ô Cào Truyện để test lại sau khi update code"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Thử cào lại
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => {
                        setEditingNoteId(issue.id);
                        setFixNoteDraft(issue.fix_note ?? "");
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-800"
                      title="Thêm/sửa ghi chú đã fix"
                    >
                      <Pencil className="h-3 w-3" />
                      Note fix
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        if (window.confirm(`Xóa báo lỗi của site '${issue.domain}'?`)) {
                          deleteMutation.mutate(issue.id);
                        }
                      }}
                      className="rounded-lg border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-500 hover:border-rose-500/40 hover:bg-rose-500/15 hover:text-rose-300"
                      title="Xóa bản ghi"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {addModalOpen && (
        <ReportSiteIssueModal
          defaults={{
            issue_type: "missing_chapters",
            source_mode: "manual",
          }}
          onClose={() => setAddModalOpen(false)}
          onReported={(created) => {
            onNotice?.(
              "ok",
              `Đã lưu site ${created.domain} vào danh sách cần update code.`,
            );
          }}
        />
      )}
    </div>
  );
}

export function UnfixedSiteIssuesPill({
  count,
  onClick,
}: {
  count: number;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
        count > 0
          ? "border-rose-500/45 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25"
          : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:bg-zinc-800"
      }`}
    >
      <Wrench className="h-3.5 w-3.5" />
      <span>Site lỗi cần update</span>
      <span
        className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
          count > 0 ? "bg-rose-500 text-white" : "bg-zinc-800 text-zinc-400"
        }`}
      >
        {count}
      </span>
    </button>
  );
}
