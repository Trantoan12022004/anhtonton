import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ExternalLink,
  Flame,
  Heart,
  MessageCircle,
  Share2,
  Trash2,
  Trophy,
} from "lucide-react";
import { bulkDeleteAnalyticsReels, fetchTopReels } from "../api";
import type { PageGroup, TopReelItem } from "../types";
import { DeletePostsModal, type DeletePostTarget } from "./DeletePostsModal";
import { formatCompactNumber, formatWatchSeconds, openUrlInApp } from "./StatusBadge";

interface TopReelsViewProps {
  pageGroups: PageGroup[];
  onSelectPage: (pageId: number) => void;
}

export function TopReelsView({ pageGroups, onSelectPage }: TopReelsViewProps) {
  const queryClient = useQueryClient();
  const [groupId, setGroupId] = useState<string>("");
  const [period, setPeriod] = useState<"24h" | "7d" | "30d" | "all">("all");
  const [sortBy, setSortBy] = useState<"views" | "delta_24h" | "engagement" | "watch_time">("views");
  const [viralOnly, setViralOnly] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [deleteTargets, setDeleteTargets] = useState<DeletePostTarget[]>([]);

  const query = useQuery({
    queryKey: ["analytics-top-reels", groupId, period, sortBy, viralOnly],
    queryFn: () =>
      fetchTopReels({
        pageGroupId: groupId ? Number(groupId) : null,
        period,
        sortBy,
        viralOnly,
        limit: 50,
      }),
  });

  const items = query.data ?? [];
  const visibleIds = useMemo(() => items.map((it) => it.id), [items]);
  const selectedVisibleCount = useMemo(
    () => visibleIds.filter((id) => selectedIds.includes(id)).length,
    [visibleIds, selectedIds],
  );
  const allVisibleSelected = visibleIds.length > 0 && selectedVisibleCount === visibleIds.length;

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds((prev) => prev.filter((id) => !visibleIds.includes(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...visibleIds])));
    }
  };

  const openDeleteForItems = (rows: TopReelItem[]) => {
    if (rows.length === 0) return;
    setDeleteTargets(
      rows.map((item) => ({
        id: item.id,
        title: item.description || `Reel #${item.fb_reel_id.slice(-6)}`,
        subtitle: `${item.page_name} · ${formatCompactNumber(item.views)} views`,
        fbObjectId: item.fb_reel_id,
      })),
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={groupId}
            onChange={(e) => setGroupId(e.target.value)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="">Tất cả Nhóm Page</option>
            {pageGroups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>

          <select
            value={period}
            onChange={(e) => setPeriod(e.target.value as typeof period)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Mọi thời gian đăng</option>
            <option value="24h">Đăng trong 24 giờ</option>
            <option value="7d">Đăng trong 7 ngày</option>
            <option value="30d">Đăng trong 30 ngày</option>
          </select>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="views">Xếp theo Tổng View</option>
            <option value="delta_24h">Xếp theo Tăng trưởng 24h</option>
            <option value="engagement">Xếp theo Tỷ lệ tương tác</option>
            <option value="watch_time">Xếp theo Thời gian xem TB</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {selectedVisibleCount > 0 && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs">
              <span className="font-medium text-rose-200">
                Đã chọn {selectedVisibleCount} bài
              </span>
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className="text-[11px] text-zinc-300 underline hover:text-white"
              >
                Bỏ chọn
              </button>
              <button
                type="button"
                onClick={() =>
                  openDeleteForItems(items.filter((it) => selectedIds.includes(it.id)))
                }
                className="inline-flex items-center gap-1 rounded-md bg-rose-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-500"
              >
                <Trash2 className="h-3 w-3" />
                Xóa {selectedVisibleCount} bài trên FB
              </button>
            </div>
          )}

          <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-orange-300">
            <input
              type="checkbox"
              checked={viralOnly}
              onChange={(e) => setViralOnly(e.target.checked)}
            />
            <Flame className="h-3.5 w-3.5" />
            <span>Chỉ hiện bài 🔥 Đang Viral</span>
          </label>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
        {query.isLoading ? (
          <div className="p-8 text-center text-xs text-zinc-400">
            Đang tổng hợp bài viết nổi bật...
          </div>
        ) : items.length === 0 ? (
          <div className="p-10 text-center text-xs text-zinc-400">
            <Trophy className="mx-auto h-7 w-7 text-zinc-600" />
            <div className="mt-2">Chưa có bài Reels nổi bật nào khớp bộ lọc.</div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                  <th className="w-10 px-3 py-3">
                    <input
                      type="checkbox"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAll}
                      title="Chọn tất cả bài đang hiển thị để xóa"
                      className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500"
                    />
                  </th>
                  <th className="px-3 py-3 font-medium">#</th>
                  <th className="px-3 py-3 font-medium">Bài Reels</th>
                  <th className="px-3 py-3 font-medium">Fanpage</th>
                  <th className="px-3 py-3 font-medium">Views</th>
                  <th className="px-3 py-3 font-medium">+24h</th>
                  <th className="px-3 py-3 font-medium">Tương tác</th>
                  <th className="px-3 py-3 font-medium">Xem TB</th>
                  <th className="px-3 py-3 text-right font-medium">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/60">
                {items.map((item, idx) => {
                  const checked = selectedIds.includes(item.id);
                  return (
                  <tr
                    key={item.id}
                    className={checked ? "bg-rose-500/5 hover:bg-rose-500/10" : "hover:bg-zinc-900/80"}
                  >
                    <td className="px-3 py-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSelect(item.id)}
                        aria-label={`Chọn xóa ${item.description || item.fb_reel_id}`}
                        className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-rose-500"
                      />
                    </td>
                    <td className="px-3 py-2.5 font-semibold text-zinc-400">#{idx + 1}</td>
                    <td className="max-w-sm px-3 py-2.5">
                      <div className="flex items-center gap-2.5">
                        {item.thumbnail_url ? (
                          <img
                            src={item.thumbnail_url}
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
                              {item.description || `Reel #${item.fb_reel_id.slice(-6)}`}
                            </span>
                            {item.is_viral && (
                              <span className="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-orange-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-orange-300">
                                <Flame className="h-2.5 w-2.5" /> Viral
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-[10px] text-zinc-500">
                            {item.published_at
                              ? new Date(item.published_at).toLocaleString("vi-VN")
                              : "—"}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => onSelectPage(item.page_id)}
                        className="text-left hover:text-indigo-300"
                      >
                        <div className="font-medium text-zinc-200">{item.page_name}</div>
                        {item.page_group_name && (
                          <div className="text-[10px] text-zinc-500">{item.page_group_name}</div>
                        )}
                      </button>
                    </td>
                    <td className="px-3 py-2.5 font-semibold text-white">
                      {formatCompactNumber(item.views)}
                    </td>
                    <td className="px-3 py-2.5 font-medium text-emerald-400">
                      {item.views_delta_24h > 0
                        ? `+${formatCompactNumber(item.views_delta_24h)}`
                        : "0"}
                    </td>
                    <td className="px-3 py-2.5 text-zinc-300">
                      <div className="flex items-center gap-2 text-[11px]">
                        <span className="inline-flex items-center gap-0.5">
                          <Heart className="h-3 w-3 text-pink-400" />
                          {formatCompactNumber(item.likes)}
                        </span>
                        <span className="inline-flex items-center gap-0.5">
                          <MessageCircle className="h-3 w-3 text-sky-400" />
                          {formatCompactNumber(item.comments)}
                        </span>
                        <span className="inline-flex items-center gap-0.5">
                          <Share2 className="h-3 w-3 text-emerald-400" />
                          {formatCompactNumber(item.shares)}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-zinc-300">
                      {formatWatchSeconds(item.avg_watch_time_ms)}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1">
                        {item.permalink_url && (
                          <button
                            type="button"
                            onClick={() =>
                              openUrlInApp(item.permalink_url!, `Reel — ${item.page_name}`)
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800"
                          >
                            <ExternalLink className="h-3 w-3" />
                            Xem
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => openDeleteForItems([item])}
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
            setSelectedIds((prev) => prev.filter((id) => !deletedIds.has(id)));
          }
          void queryClient.invalidateQueries({ queryKey: ["analytics-top-reels"] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-page-detail"] });
          void queryClient.invalidateQueries({ queryKey: ["analytics-page-growth"] });
          void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
        }}
      />
    </div>
  );
}
