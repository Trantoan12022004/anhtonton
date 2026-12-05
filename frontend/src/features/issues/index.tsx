import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  Flag,
  Globe,
  Plus,
  RefreshCw,
  Search,
  ServerCrash,
} from "lucide-react";
import { fetchStorySiteIssues } from "../media/components/story/api";
import { ReportSiteIssueModal } from "../media/components/story/ReportSiteIssueModal";
import type {
  StorySiteIssue,
  StorySiteIssueStatus,
  StorySiteIssueType,
} from "../media/components/story/types";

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
  if (!url) return;
  if (window.desktopApi) {
    void window.desktopApi.openInAppBrowser(url, { title, width: 1140, height: 780 });
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

const ISSUE_TYPE_BADGE: Record<
  string,
  { label: string; className: string }
> = {
  scrape_error: {
    label: "Lỗi không cào được",
    className: "border-rose-500/40 bg-rose-500/15 text-rose-200",
  },
  cms_publish_error: {
    label: "Lỗi đăng CMS",
    className: "border-fuchsia-500/40 bg-fuchsia-500/15 text-fuchsia-200",
  },
  missing_chapters: {
    label: "Cào thiếu chương",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-200",
  },
};

const ISSUE_STATUS_BADGE: Record<
  StorySiteIssueStatus,
  { label: string; className: string }
> = {
  unfixed: {
    label: "Chưa cập nhật",
    className: "border-rose-500/40 bg-rose-500/15 text-rose-200",
  },
  in_progress: {
    label: "Đang xử lý",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-200",
  },
  fixed: {
    label: "Đã cập nhật",
    className: "border-emerald-500/40 bg-emerald-500/15 text-emerald-200",
  },
};

export function IssuesCenterModule() {
  const [statusFilter, setStatusFilter] = useState<"all" | StorySiteIssueStatus>("all");
  const [typeFilter, setTypeFilter] = useState<"" | StorySiteIssueType>("");
  const [sourceFilter, setSourceFilter] = useState<"" | "manual" | "auto">("");
  const [searchText, setSearchText] = useState("");
  const [copiedId, setCopiedId] = useState<string | number | null>(null);
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const issuesQuery = useQuery({
    queryKey: ["story-site-issues", statusFilter, typeFilter, sourceFilter, searchText],
    queryFn: () =>
      fetchStorySiteIssues({
        status: statusFilter,
        issue_type: typeFilter,
        source_mode: sourceFilter,
        q: searchText,
      }),
    refetchInterval: 30000,
  });

  const handleCopyUrl = async (issue: StorySiteIssue) => {
    if (!issue.sample_url) return;
    await navigator.clipboard.writeText(issue.sample_url);
    setCopiedId(issue.id);
    window.setTimeout(() => setCopiedId(null), 1500);
  };

  const data = issuesQuery.data;
  const stats = data?.stats ?? {
    total: 0,
    unfixed: 0,
    in_progress: 0,
    fixed: 0,
    scrape_error_unfixed: 0,
    cms_publish_error_unfixed: 0,
    missing_chapters_unfixed: 0,
  };
  const items = data?.items ?? [];
  const configured = data ? data.configured : true;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-semibold tracking-tight text-white">
            <Flag className="h-6 w-6 text-amber-400" />
            Báo lỗi &amp; Theo dõi Site Truyện
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Theo dõi tiến độ xử lý các site lỗi cào, lỗi đăng CMS đích hoặc thiếu chương và gửi báo cáo mới.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void issuesQuery.refetch()}
            disabled={issuesQuery.isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${issuesQuery.isFetching ? "animate-spin" : ""}`} />
            Làm mới
          </button>
          <button
            type="button"
            disabled={Boolean(data && !data.configured)}
            onClick={() => setAddModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            Gửi báo lỗi mới
          </button>
        </div>
      </div>

      {/* Banner */}
      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/35 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-75 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* Sync Error Alert */}
      {data?.sync_error && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
            <span>
              <strong>Không thể tải danh sách báo lỗi:</strong> {data.sync_error}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void issuesQuery.refetch()}
            className="rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] font-medium hover:bg-rose-500/25"
          >
            Thử lại
          </button>
        </div>
      )}

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button
          type="button"
          onClick={() => setStatusFilter(statusFilter === "unfixed" ? "all" : "unfixed")}
          className={`rounded-xl border p-3.5 text-left transition ${
            statusFilter === "unfixed"
              ? "border-rose-500/70 bg-rose-500/15"
              : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
          }`}
        >
          <div className="text-xs font-medium text-rose-300">Chưa cập nhật</div>
          <div className="mt-1 text-2xl font-bold text-white">{stats.unfixed}</div>
          <div className="mt-0.5 truncate text-[11px] text-zinc-400">
            {stats.scrape_error_unfixed} lỗi cào · {stats.cms_publish_error_unfixed} lỗi CMS ·{" "}
            {stats.missing_chapters_unfixed} thiếu chương
          </div>
        </button>

        <button
          type="button"
          onClick={() => setStatusFilter(statusFilter === "in_progress" ? "all" : "in_progress")}
          className={`rounded-xl border p-3.5 text-left transition ${
            statusFilter === "in_progress"
              ? "border-amber-500/70 bg-amber-500/15"
              : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
          }`}
        >
          <div className="text-xs font-medium text-amber-300">Đang xử lý</div>
          <div className="mt-1 text-2xl font-bold text-white">{stats.in_progress}</div>
          <div className="mt-0.5 text-[11px] text-zinc-500">Admin đang kiểm tra</div>
        </button>

        <button
          type="button"
          onClick={() => setStatusFilter(statusFilter === "fixed" ? "all" : "fixed")}
          className={`rounded-xl border p-3.5 text-left transition ${
            statusFilter === "fixed"
              ? "border-emerald-500/70 bg-emerald-500/15"
              : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
          }`}
        >
          <div className="text-xs font-medium text-emerald-300">Đã cập nhật</div>
          <div className="mt-1 text-2xl font-bold text-white">{stats.fixed}</div>
          <div className="mt-0.5 text-[11px] text-zinc-500">Đã xử lý xong</div>
        </button>

        <button
          type="button"
          onClick={() => setStatusFilter("all")}
          className={`rounded-xl border p-3.5 text-left transition ${
            statusFilter === "all"
              ? "border-indigo-500/70 bg-indigo-500/15"
              : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
          }`}
        >
          <div className="text-xs font-medium text-indigo-300">Tổng báo cáo</div>
          <div className="mt-1 text-2xl font-bold text-white">{stats.total}</div>
          <div className="mt-0.5 text-[11px] text-zinc-500">Tổng số báo cáo đã ghi nhận</div>
        </button>
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
        <div className="inline-flex rounded-lg border border-zinc-800 bg-zinc-950 p-0.5 text-xs">
          {(
            [
              { id: "all", label: `Tất cả (${stats.total})` },
              { id: "unfixed", label: `Chưa cập nhật (${stats.unfixed})` },
              { id: "in_progress", label: `Đang xử lý (${stats.in_progress})` },
              { id: "fixed", label: `Đã cập nhật (${stats.fixed})` },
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
          onChange={(e) => setTypeFilter(e.target.value as "" | StorySiteIssueType)}
          className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">Mọi loại lỗi</option>
          <option value="scrape_error">Lỗi không cào được</option>
          <option value="cms_publish_error">Lỗi đăng CMS</option>
          <option value="missing_chapters">Cào thiếu chương</option>
        </select>

        <select
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value as "" | "manual" | "auto")}
          className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">Mọi nguồn</option>
          <option value="manual">Cào tay</option>
          <option value="auto">Auto Reels</option>
        </select>

        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
          <input
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="Tìm domain nguồn, site CMS đích, URL, lỗi, lý do..."
            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-2.5 text-xs text-white placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {/* Issues List (Synced Read-Only Status) */}
      {issuesQuery.isLoading ? (
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-12 text-center text-xs text-zinc-400">
          Đang tải danh sách báo lỗi...
        </div>
      ) : !configured ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-10 text-center text-xs text-zinc-400">
          Hệ thống tiếp nhận báo lỗi hiện chưa được kích hoạt. Vui lòng thử lại sau hoặc liên hệ quản trị viên.
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-12 text-center text-xs text-zinc-500">
          <Flag className="mx-auto mb-2 h-7 w-7 text-zinc-600" />
          Chưa có báo lỗi nào khớp bộ lọc hiện tại.
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((issue) => {
            const typeBadge = ISSUE_TYPE_BADGE[issue.issue_type] ?? ISSUE_TYPE_BADGE.scrape_error;
            const stBadge = ISSUE_STATUS_BADGE[issue.status] ?? ISSUE_STATUS_BADGE.unfixed;

            return (
              <div
                key={`${issue.id}-${issue.domain}-${issue.issue_type}`}
                className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4 transition hover:border-zinc-700"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1 space-y-2">
                    {/* Top Badges */}
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[10px] font-semibold ${stBadge.className}`}
                      >
                        {issue.status === "fixed" ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : issue.status === "in_progress" ? (
                          <Clock className="h-3 w-3" />
                        ) : (
                          <AlertTriangle className="h-3 w-3" />
                        )}
                        {issue.status_label || stBadge.label}
                      </span>

                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${typeBadge.className}`}
                      >
                        {typeBadge.label}
                      </span>

                      <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-950 px-2 py-0.5 text-[10px] text-zinc-200">
                        <Globe className="h-3 w-3 text-sky-400" />
                        {issue.domain}
                      </span>

                      {issue.cms_target_domain && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-fuchsia-500/40 bg-fuchsia-500/15 px-2 py-0.5 text-[10px] font-medium text-fuchsia-200">
                          <ServerCrash className="h-3 w-3" />
                          CMS đích: {issue.cms_target_domain}
                        </span>
                      )}

                      <span className="rounded-full border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-[10px] text-zinc-400">
                        {issue.source_mode === "auto" ? "Auto Reels" : "Cào tay"}
                      </span>

                      <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] font-semibold text-zinc-300">
                        {issue.occurrence_count} lần báo
                      </span>
                    </div>

                    {/* Title & URL */}
                    {issue.story_title && (
                      <div className="text-sm font-semibold text-white">{issue.story_title}</div>
                    )}

                    {issue.sample_url && (
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <button
                          type="button"
                          onClick={() => openUrlInApp(issue.sample_url, `Kiểm tra — ${issue.domain}`)}
                          className="inline-flex max-w-full items-center gap-1 truncate text-left font-mono text-[11px] text-sky-300 underline decoration-sky-500/40 underline-offset-2 hover:text-sky-200"
                          title={issue.sample_url}
                        >
                          <ExternalLink className="h-3 w-3 shrink-0" />
                          <span className="truncate">{issue.sample_url}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleCopyUrl(issue)}
                          className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-800"
                        >
                          {copiedId === issue.id ? (
                            <Check className="h-3 w-3 text-emerald-400" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          Copy URL
                        </button>
                      </div>
                    )}

                    {/* Chapters counts if present */}
                    {(issue.scraped_chapters !== null || issue.expected_chapters !== null) && (
                      <div className="text-[11px] text-zinc-400">
                        Cào được:{" "}
                        <strong className="text-zinc-200">{issue.scraped_chapters ?? "?"}</strong>{" "}
                        chương
                        {issue.expected_chapters !== null && (
                          <>
                            {" "}
                            · Thực tế:{" "}
                            <strong className="text-amber-300">{issue.expected_chapters}</strong>{" "}
                            chương
                          </>
                        )}
                      </div>
                    )}

                    {/* Error Message */}
                    {issue.error_message && (
                      <div className="rounded-xl border border-rose-500/25 bg-rose-950/20 px-3 py-2 font-mono text-[11px] text-rose-200">
                        <strong>Lỗi:</strong> {issue.error_message}
                      </div>
                    )}

                    {/* User Note / Reason */}
                    {issue.user_note && (
                      <div className="rounded-xl border border-amber-500/25 bg-amber-950/20 px-3 py-2 text-xs text-amber-100">
                        <strong className="text-amber-300">Lý do / Ghi chú người gửi: </strong>
                        <span className="whitespace-pre-wrap">{issue.user_note}</span>
                      </div>
                    )}

                    {/* Admin Fix Note */}
                    {issue.fix_note && (
                      <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 px-3 py-2 text-xs text-emerald-100">
                        <strong className="text-emerald-300">Phản hồi từ Admin: </strong>
                        <span className="whitespace-pre-wrap">{issue.fix_note}</span>
                      </div>
                    )}
                  </div>

                  {/* Timestamps */}
                  <div className="shrink-0 space-y-1 text-right text-[10px] text-zinc-500">
                    {issue.last_seen_at && <div>Cập nhật: {formatDateTime(issue.last_seen_at)}</div>}
                    {issue.first_seen_at && <div>Gửi lần đầu: {formatDateTime(issue.first_seen_at)}</div>}
                    {issue.fixed_at && (
                      <div className="text-emerald-400">Đã fix: {formatDateTime(issue.fixed_at)}</div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Report New Issue Modal */}
      {addModalOpen && (
        <ReportSiteIssueModal
          defaults={{
            issue_type: "missing_chapters",
            source_mode: "manual",
          }}
          onClose={() => setAddModalOpen(false)}
          onReported={(created) => {
            setBanner({
              tone: "ok",
              text: `Đã gửi báo cáo cho '${created.cms_target_domain || created.domain}'.`,
            });
          }}
        />
      )}
    </div>
  );
}
