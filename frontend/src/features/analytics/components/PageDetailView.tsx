import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  BarChart3,
  Clock,
  ExternalLink,
  Eye,
  Flame,
  Heart,
  KeyRound,
  LineChart as LineChartIcon,
  Lock,
  MessageCircle,
  RefreshCw,
  Repeat2,
  Share2,
  ShieldCheck,
  Trash2,
  TrendingUp,
  Trophy,
  Unlink2,
  Unlock,
  Users,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { bulkDeleteAnalyticsReels, fetchPageDetail, fetchPageGrowth } from "../api";
import type { GrowthMode, GrowthRange, ReelItem } from "../types";
import { DeletePostsModal, type DeletePostTarget } from "./DeletePostsModal";
import { CopyPageNameButton, ManualPostButton } from "./ManualPostButton";
import {
  PageStatusBadge,
  formatCompactNumber,
  formatWatchSeconds,
  openUrlInApp,
} from "./StatusBadge";

interface PageDetailViewProps {
  pageId: number;
  onBack: () => void;
  onNavigateToTokens: () => void;
  onSyncPage: (pageId: number) => void;
  onOpenLock: (pageId: number, pageName: string) => void;
  onUnlockPage: (pageId: number) => void;
  onVerifyUnlockPage?: (pageId: number) => void;
  onOpenDetach?: (pageId: number) => void;
  onOpenTopViewRepost?: (pageId: number, pageName: string, sortMode?: "top_views" | "latest") => void;
  onRepostReel?: (pageId: number, pageName: string, reelId: number) => void;
  isSyncing: boolean;
  isVerifyingUnlock?: boolean;
}

type ReelSortKey = "published_at" | "views" | "views_delta_24h" | "engagement_rate" | "avg_watch_time_ms";

export function PageDetailView({
  pageId,
  onBack,
  onNavigateToTokens,
  onSyncPage,
  onOpenLock,
  onUnlockPage,
  onVerifyUnlockPage,
  onOpenDetach,
  onOpenTopViewRepost,
  onRepostReel,
  isSyncing,
  isVerifyingUnlock = false,
}: PageDetailViewProps) {
  const queryClient = useQueryClient();
  const [growthMode, setGrowthMode] = useState<GrowthMode>("cumulative");
  const [growthRange, setGrowthRange] = useState<GrowthRange>("7d");
  const [selectedReelIds, setSelectedReelIds] = useState<number[]>([]);
  const [selectedDeleteIds, setSelectedDeleteIds] = useState<number[]>([]);
  const [deleteTargets, setDeleteTargets] = useState<DeletePostTarget[]>([]);
  const [sortBy, setSortBy] = useState<ReelSortKey>("published_at");
  const [viralOnly, setViralOnly] = useState(false);

  const detailQuery = useQuery({
    queryKey: ["analytics-page-detail", pageId],
    queryFn: () => fetchPageDetail(pageId),
  });

  const growthQuery = useQuery({
    queryKey: ["analytics-page-growth", pageId, selectedReelIds, growthMode, growthRange],
    queryFn: () =>
      fetchPageGrowth({
        pageId,
        reelIds: selectedReelIds.length > 0 ? selectedReelIds : undefined,
        mode: growthMode,
        range: growthRange,
      }),
  });

  const detail = detailQuery.data;
  const page = detail?.page;

  const sortedReels = useMemo(() => {
    let list = [...(detail?.reels ?? [])];
    if (viralOnly) list = list.filter((r) => r.is_viral);
    list.sort((a, b) => {
      if (sortBy === "published_at") {
        const ta = a.published_at ? new Date(a.published_at).getTime() : 0;
        const tb = b.published_at ? new Date(b.published_at).getTime() : 0;
        return tb - ta;
      }
      return b[sortBy] - a[sortBy];
    });
    return list;
  }, [detail?.reels, sortBy, viralOnly]);

  const toggleChartReel = (reelId: number) => {
    setSelectedReelIds((prev) => {
      if (prev.includes(reelId)) return prev.filter((id) => id !== reelId);
      if (prev.length >= 6) return [...prev.slice(1), reelId];
      return [...prev, reelId];
    });
  };

  const visibleReelIds = useMemo(() => sortedReels.map((r) => r.id), [sortedReels]);
  const selectedDeleteVisibleCount = useMemo(
    () => visibleReelIds.filter((id) => selectedDeleteIds.includes(id)).length,
    [visibleReelIds, selectedDeleteIds],
  );
  const allVisibleSelected =
    visibleReelIds.length > 0 && selectedDeleteVisibleCount === visibleReelIds.length;

  const toggleDeleteReel = (reelId: number) => {
    setSelectedDeleteIds((prev) =>
      prev.includes(reelId) ? prev.filter((id) => id !== reelId) : [...prev, reelId],
    );
  };

  const toggleSelectAllDelete = () => {
    if (allVisibleSelected) {
      setSelectedDeleteIds((prev) => prev.filter((id) => !visibleReelIds.includes(id)));
    } else {
      setSelectedDeleteIds((prev) => Array.from(new Set([...prev, ...visibleReelIds])));
    }
  };

  const openDeleteModalForReels = (reelsToDelete: ReelItem[]) => {
    if (!page || reelsToDelete.length === 0) return;
    setDeleteTargets(
      reelsToDelete.map((r) => ({
        id: r.id,
        title: r.description || `Reel #${r.fb_reel_id.slice(-6)}`,
        subtitle: `${page.name} · ${formatCompactNumber(r.views)} views`,
        fbObjectId: r.fb_reel_id,
      })),
    );
  };

  if (detailQuery.isLoading || !page) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 text-sm text-zinc-400 hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          Quay lại danh sách Fanpage
        </button>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-8 text-center text-sm text-zinc-400">
          Đang tải chi tiết Fanpage &amp; danh sách Reels...
        </div>
      </div>
    );
  }

  const eff = page.effective_status;
  const avgEngagement =
    detail.reels.length > 0
      ? Math.round(page.total_reel_engagements / detail.reels.length)
      : 0;

  return (
    <div className="space-y-6">
      {/* Top Breadcrumb + Page Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 hover:text-indigo-300"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Quay lại danh sách Fanpage
          </button>

          <div className="flex items-center gap-3">
            {page.avatar_url ? (
              <img src={page.avatar_url} alt="" className="h-12 w-12 rounded-xl object-cover" />
            ) : (
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-zinc-800 text-sm font-semibold text-zinc-300">
                {page.name.slice(0, 2).toUpperCase()}
              </div>
            )}
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-xl font-semibold text-white">{page.name}</h1>
                <CopyPageNameButton pageName={page.name} size="sm" />
                <PageStatusBadge status={eff} />
                {page.page_group_name && (
                  <span
                    className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium text-white"
                    style={{ backgroundColor: `${page.page_group_color ?? "#10b981"}33` }}
                  >
                    <span
                      className="h-1.5 w-1.5 rounded-full"
                      style={{ backgroundColor: page.page_group_color ?? "#10b981" }}
                    />
                    {page.page_group_name}
                  </span>
                )}
              </div>
              <div className="mt-0.5 text-xs text-zinc-400">
                ID: <span className="font-mono text-zinc-300">{page.fb_page_id}</span>
                {page.category ? ` · ${page.category}` : ""}
              </div>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ManualPostButton fbPageId={page.fb_page_id} pageName={page.name} showLabel />

          <button
            type="button"
            onClick={() => openUrlInApp(page.page_url, `Fanpage — ${page.name}`)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            Mở Page trong app
          </button>

          {onOpenTopViewRepost && (
            <>
              <button
                type="button"
                onClick={() => onOpenTopViewRepost(page.id, page.name, "latest")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
              >
                <Clock className="h-3.5 w-3.5" />
                Đăng lại bài mới nhất
              </button>
              <button
                type="button"
                onClick={() => onOpenTopViewRepost(page.id, page.name, "top_views")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25"
              >
                <Trophy className="h-3.5 w-3.5" />
                Đăng lại Top View
              </button>
            </>
          )}

          {eff.status === "locked_post_error" && onVerifyUnlockPage && (
            <button
              type="button"
              disabled={isVerifyingUnlock}
              onClick={() => onVerifyUnlockPage(page.id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {isVerifyingUnlock ? "Đang kiểm tra..." : "Kiểm tra lại & Mở khóa"}
            </button>
          )}

          {eff.can_manual_unlock ? (
            <button
              type="button"
              onClick={() => onUnlockPage(page.id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <Unlock className="h-3.5 w-3.5" />
              Mở khóa Page
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onOpenLock(page.id, page.name)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-orange-500/40 bg-orange-500/10 px-3 py-1.5 text-xs font-medium text-orange-200 hover:bg-orange-500/20"
            >
              <Lock className="h-3.5 w-3.5" />
              Khóa Page (theo giờ)
            </button>
          )}

          {onOpenDetach && (
            <button
              type="button"
              onClick={() => onOpenDetach(page.id)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20"
            >
              <Unlink2 className="h-3.5 w-3.5" />
              Gỡ khỏi Token
            </button>
          )}

          <button
            type="button"
            onClick={() => onSyncPage(page.id)}
            disabled={isSyncing}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isSyncing ? "animate-spin" : ""}`} />
            Làm mới Page
          </button>
        </div>
      </div>

      {/* Lock / Token Alert Banner */}
      {(eff.lock_reason || eff.locked_tokens.length > 0 || page.last_error) && (
        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3.5 text-xs ${
            eff.status === "locked_by_token"
              ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
              : eff.status === "partial_token_lock"
                ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                : "border-orange-500/35 bg-orange-500/10 text-orange-200"
          }`}
        >
          <div className="space-y-1">
            {eff.lock_reason && (
              <div>
                <strong>Trạng thái khóa:</strong> {eff.lock_reason}
              </div>
            )}
            {page.last_error && (
              <div className="text-rose-300">
                <strong>Lỗi đồng bộ gần nhất:</strong> {page.last_error}
              </div>
            )}
          </div>
          {eff.locked_tokens.length > 0 && (
            <button
              type="button"
              onClick={onNavigateToTokens}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-current/30 bg-black/30 px-3 py-1.5 font-medium hover:bg-black/50"
            >
              <KeyRound className="h-3.5 w-3.5" />
              Mở tab Token để xử lý
            </button>
          )}
        </div>
      )}

      {/* 4 KPI Cards */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          icon={<Users className="h-4 w-4 text-sky-400" />}
          label="Người theo dõi"
          value={page.followers_count.toLocaleString("vi-VN")}
          sub={`${page.fan_count.toLocaleString("vi-VN")} lượt thích trang`}
        />
        <KpiCard
          icon={<Eye className="h-4 w-4 text-indigo-400" />}
          label="Tổng View Reels"
          value={formatCompactNumber(page.total_reel_views)}
          sub={`Trên ${page.reels_count} bài Reels đã quét`}
        />
        <KpiCard
          icon={<TrendingUp className="h-4 w-4 text-emerald-400" />}
          label="Tăng trưởng View (24h)"
          value={`+${formatCompactNumber(page.views_delta_24h)}`}
          sub={`${page.viral_reels_count} bài đang viral`}
        />
        <KpiCard
          icon={<Heart className="h-4 w-4 text-pink-400" />}
          label="Tương tác TB / Reel"
          value={formatCompactNumber(avgEngagement)}
          sub={`Tổng ${formatCompactNumber(page.total_reel_engagements)} tương tác`}
        />
      </div>

      {/* Multi-Series Growth Chart (Cumulative Line + Velocity Bar) */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">
              Biểu đồ tăng trưởng lượt View các bài Reels
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              {selectedReelIds.length > 0
                ? `Đang so sánh ${selectedReelIds.length} bài đã tick chọn từ bảng bên dưới.`
                : "Mặc định hiển thị Top 5 bài nhiều view nhất (tick chọn ở bảng Reels để đổi bài so sánh)."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {selectedReelIds.length > 0 && (
              <button
                type="button"
                onClick={() => setSelectedReelIds([])}
                className="rounded-lg border border-zinc-700 px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Về Top 5 mặc định
              </button>
            )}

            <div className="inline-flex rounded-lg border border-zinc-700 bg-zinc-950 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setGrowthMode("cumulative")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                  growthMode === "cumulative"
                    ? "bg-indigo-600 text-white"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <LineChartIcon className="h-3.5 w-3.5" />
                Tổng tích lũy
              </button>
              <button
                type="button"
                onClick={() => setGrowthMode("delta")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                  growthMode === "delta"
                    ? "bg-indigo-600 text-white"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <BarChart3 className="h-3.5 w-3.5" />
                View tăng mỗi kỳ
              </button>
            </div>

            <div className="inline-flex rounded-lg border border-zinc-700 bg-zinc-950 p-0.5 text-xs">
              {(["24h", "7d", "30d", "all"] as GrowthRange[]).map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setGrowthRange(r)}
                  className={`rounded-md px-2 py-1 font-medium transition ${
                    growthRange === r
                      ? "bg-zinc-800 text-white"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {r === "all" ? "Tất cả" : r}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="mt-4 h-72 w-full">
          {!growthQuery.data || growthQuery.data.points.length === 0 ? (
            <div className="flex h-full items-center justify-center rounded-xl border border-dashed border-zinc-800 text-xs text-zinc-500">
              Chưa có dữ liệu snapshot. Hãy bấm &ldquo;Làm mới Page&rdquo; để bắt đầu ghi nhận lịch sử tăng trưởng View.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              {growthMode === "cumulative" ? (
                <LineChart data={growthQuery.data.points}>
                  <CartesianGrid stroke="#27272a" strokeDasharray="3 3" />
                  <XAxis dataKey="label" stroke="#a1a1aa" fontSize={11} />
                  <YAxis stroke="#a1a1aa" fontSize={11} tickFormatter={formatCompactNumber} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#18181b",
                      borderColor: "#3f3f46",
                      borderRadius: "0.75rem",
                      fontSize: "12px",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: "11px" }} />
                  {growthQuery.data.series.map((s) => (
                    <Line
                      key={s.data_key}
                      type="monotone"
                      dataKey={s.data_key}
                      name={s.label}
                      stroke={s.color}
                      strokeWidth={2}
                      dot={{ r: 3 }}
                      activeDot={{ r: 5 }}
                    />
                  ))}
                </LineChart>
              ) : (
                <BarChart data={growthQuery.data.points}>
                  <CartesianGrid stroke="#27272a" strokeDasharray="3 3" />
                  <XAxis dataKey="label" stroke="#a1a1aa" fontSize={11} />
                  <YAxis stroke="#a1a1aa" fontSize={11} tickFormatter={formatCompactNumber} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#18181b",
                      borderColor: "#3f3f46",
                      borderRadius: "0.75rem",
                      fontSize: "12px",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: "11px" }} />
                  {growthQuery.data.series.map((s) => (
                    <Bar
                      key={s.data_key}
                      dataKey={s.data_key}
                      name={s.label}
                      fill={s.color}
                      radius={[4, 4, 0, 0]}
                    />
                  ))}
                </BarChart>
              )}
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* Top 5 Featured Reels of this Page */}
      {detail.top_reels.length > 0 && (
        <div className="space-y-2.5">
          <h2 className="text-sm font-semibold text-zinc-200">
            Bài viết nổi bật của Page (Top 5)
          </h2>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
            {detail.top_reels.map((r, idx) => (
              <div
                key={r.id}
                className="flex flex-col justify-between rounded-xl border border-zinc-800 bg-zinc-900/60 p-3 text-xs"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-bold text-indigo-300">
                      #{idx + 1}
                    </span>
                    {r.is_viral && (
                      <span className="inline-flex items-center gap-0.5 rounded-full bg-orange-500/20 px-2 py-0.5 text-[10px] font-semibold text-orange-300">
                        <Flame className="h-3 w-3" /> Viral
                      </span>
                    )}
                  </div>
                  <p className="mt-2 line-clamp-2 text-zinc-200">
                    {r.description || `Reel #${r.fb_reel_id.slice(-6)}`}
                  </p>
                </div>
                <div className="mt-3 flex items-center justify-between border-t border-zinc-800/80 pt-2">
                  <div>
                    <div className="font-semibold text-white">{formatCompactNumber(r.views)} view</div>
                    <div className="text-[10px] text-emerald-400">
                      +{formatCompactNumber(r.views_delta_24h)} (24h)
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    {r.permalink_url && (
                      <button
                        type="button"
                        onClick={() => openUrlInApp(r.permalink_url!, `Reel — ${page.name}`)}
                        className="rounded-lg border border-zinc-700 p-1.5 text-zinc-300 hover:bg-zinc-800"
                        title="Mở Reel trong cửa sổ Chromium của app"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => openDeleteModalForReels([r])}
                      className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                      title="Xóa bài viết này trên Facebook"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Full Reels Table */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/50">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 p-4">
          <div>
            <h2 className="text-sm font-semibold text-white">
              Danh sách bài Reels ({sortedReels.length})
            </h2>
            <p className="text-[11px] text-zinc-500">
              Tick chọn 1 hoặc nhiều bài để xóa trên Facebook, hoặc bấm biểu tượng biểu đồ để so sánh tối đa 6 bài.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {selectedDeleteIds.length > 0 && (
              <div className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs">
                <span className="font-medium text-rose-200">
                  Đã chọn {selectedDeleteIds.length} bài
                </span>
                <button
                  type="button"
                  onClick={() => setSelectedDeleteIds([])}
                  className="text-[11px] text-zinc-300 underline hover:text-white"
                >
                  Bỏ chọn
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const selected = (detail.reels ?? []).filter((r) =>
                      selectedDeleteIds.includes(r.id),
                    );
                    openDeleteModalForReels(selected);
                  }}
                  className="inline-flex items-center gap-1 rounded-md bg-rose-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-500"
                >
                  <Trash2 className="h-3 w-3" />
                  Xóa {selectedDeleteIds.length} bài trên FB
                </button>
              </div>
            )}

            <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-orange-300">
              <input
                type="checkbox"
                checked={viralOnly}
                onChange={(e) => setViralOnly(e.target.checked)}
              />
              <Flame className="h-3.5 w-3.5" />
              <span>Chỉ bài đang viral</span>
            </label>

            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as ReelSortKey)}
              className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value="published_at">Mới đăng nhất</option>
              <option value="views">Nhiều view nhất</option>
              <option value="views_delta_24h">Tăng trưởng nhanh nhất (24h)</option>
              <option value="engagement_rate">Tỷ lệ tương tác cao nhất</option>
              <option value="avg_watch_time_ms">Thời gian xem TB cao nhất</option>
            </select>
          </div>
        </div>

        {sortedReels.length === 0 ? (
          <div className="p-8 text-center text-xs text-zinc-400">
            Chưa có bài Reels nào. Bấm &ldquo;Làm mới Page&rdquo; để tải danh sách Reels từ Meta Graph API.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                  <th className="w-10 px-3 py-2.5">
                    <input
                      type="checkbox"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAllDelete}
                      title="Chọn tất cả bài đang hiển thị để xóa"
                      className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500"
                    />
                  </th>
                  <th className="px-3 py-2.5 font-medium">Bài Reels</th>
                  <th className="px-3 py-2.5 font-medium">Views</th>
                  <th className="px-3 py-2.5 font-medium">+24h</th>
                  <th className="px-3 py-2.5 font-medium">Reach</th>
                  <th className="px-3 py-2.5 font-medium">Tương tác</th>
                  <th className="px-3 py-2.5 font-medium">Xem TB</th>
                  <th className="px-3 py-2.5 font-medium">Eng %</th>
                  <th className="px-3 py-2.5 text-right font-medium">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/60">
                {sortedReels.map((r: ReelItem) => {
                  const chartSelected = selectedReelIds.includes(r.id);
                  const deleteChecked = selectedDeleteIds.includes(r.id);
                  return (
                    <tr
                      key={r.id}
                      className={deleteChecked ? "bg-rose-500/5 hover:bg-rose-500/10" : "hover:bg-zinc-900/70"}
                    >
                      <td className="px-3 py-2.5">
                        <input
                          type="checkbox"
                          checked={deleteChecked}
                          onChange={() => toggleDeleteReel(r.id)}
                          aria-label={`Chọn xóa ${r.description || r.fb_reel_id}`}
                          className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500"
                        />
                      </td>
                      <td className="max-w-xs px-3 py-2.5">
                        <div className="flex items-center gap-2.5">
                          {r.thumbnail_url ? (
                            <img
                              src={r.thumbnail_url}
                              alt=""
                              className="h-11 w-8 shrink-0 rounded object-cover"
                            />
                          ) : (
                            <div className="flex h-11 w-8 shrink-0 items-center justify-center rounded bg-zinc-800 text-[10px] text-zinc-500">
                              Reel
                            </div>
                          )}
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="truncate font-medium text-zinc-100">
                                {r.description || `Reel #${r.fb_reel_id.slice(-6)}`}
                              </span>
                              {r.is_viral && (
                                <span className="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-orange-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-orange-300">
                                  <Flame className="h-2.5 w-2.5" /> Viral
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 text-[10px] text-zinc-500">
                              {r.published_at
                                ? new Date(r.published_at).toLocaleString("vi-VN")
                                : "—"}
                              {r.length_seconds ? ` · ${Math.round(r.length_seconds)}s` : ""}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 font-semibold text-white">
                        {formatCompactNumber(r.views)}
                      </td>
                      <td className="px-3 py-2.5 font-medium text-emerald-400">
                        {r.views_delta_24h > 0 ? `+${formatCompactNumber(r.views_delta_24h)}` : "0"}
                      </td>
                      <td className="px-3 py-2.5 text-zinc-300">
                        {formatCompactNumber(r.reach)}
                      </td>
                      <td className="px-3 py-2.5 text-zinc-300">
                        <div className="flex items-center gap-2 text-[11px]">
                          <span className="inline-flex items-center gap-0.5">
                            <Heart className="h-3 w-3 text-pink-400" />
                            {formatCompactNumber(r.likes)}
                          </span>
                          <span className="inline-flex items-center gap-0.5">
                            <MessageCircle className="h-3 w-3 text-sky-400" />
                            {formatCompactNumber(r.comments)}
                          </span>
                          <span className="inline-flex items-center gap-0.5">
                            <Share2 className="h-3 w-3 text-emerald-400" />
                            {formatCompactNumber(r.shares)}
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-zinc-300">
                        {formatWatchSeconds(r.avg_watch_time_ms)}
                      </td>
                      <td className="px-3 py-2.5 text-zinc-300">{r.engagement_rate.toFixed(1)}%</td>
                      <td className="px-3 py-2.5 text-right">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => toggleChartReel(r.id)}
                            title={
                              chartSelected
                                ? "Bỏ khỏi biểu đồ so sánh"
                                : "Thêm vào biểu đồ so sánh (tối đa 6 bài)"
                            }
                            className={`inline-flex items-center rounded-lg border p-1.5 ${
                              chartSelected
                                ? "border-indigo-500/60 bg-indigo-500/20 text-indigo-300"
                                : "border-zinc-700 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                            }`}
                          >
                            <LineChartIcon className="h-3.5 w-3.5" />
                          </button>
                          {onRepostReel && (
                            <button
                              type="button"
                              onClick={() => onRepostReel(page.id, page.name, r.id)}
                              title="Đăng lại bài này lên chính Page này"
                              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20"
                            >
                              <Repeat2 className="h-3 w-3" />
                              Đăng lại
                            </button>
                          )}
                          {r.permalink_url && (
                            <button
                              type="button"
                              onClick={() => openUrlInApp(r.permalink_url!, `Reel — ${page.name}`)}
                              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800"
                            >
                              <ExternalLink className="h-3 w-3" />
                              Xem
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => openDeleteModalForReels([r])}
                            title="Xóa bài viết này trên Facebook"
                            className="inline-flex items-center rounded-lg border border-rose-500/40 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <DeletePostsModal
        open={deleteTargets.length > 0}
        targets={deleteTargets}
        onClose={() => setDeleteTargets([])}
        onExecute={(removeLocalIfMissing) =>
          bulkDeleteAnalyticsReels(
            deleteTargets.map((t) => t.id),
            removeLocalIfMissing,
          )
        }
        onCompleted={(res) => {
          const deletedIds = new Set(
            res.results.filter((r) => r.status === "deleted").map((r) => r.target_id),
          );
          if (deletedIds.size > 0) {
            setSelectedDeleteIds((prev) => prev.filter((id) => !deletedIds.has(id)));
            setSelectedReelIds((prev) => prev.filter((id) => !deletedIds.has(id)));
          }
          void queryClient.invalidateQueries({ queryKey: ["analytics-page-detail", pageId] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-page-growth", pageId] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-top-reels"] });
          void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
        }}
      />
    </div>
  );
}

function KpiCard({
  icon,
  label,
  value,
  sub,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  sub: string;
}) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
      <div className="flex items-center gap-2 text-xs text-zinc-400">
        {icon}
        <span>{label}</span>
      </div>
      <div className="mt-2 text-2xl font-semibold text-white">{value}</div>
      <div className="mt-0.5 text-[11px] text-zinc-500">{sub}</div>
    </div>
  );
}
