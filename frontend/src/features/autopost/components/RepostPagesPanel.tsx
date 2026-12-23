import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  ExternalLink,
  Eye,
  Film,
  Loader2,
  RefreshCw,
  Search,
  ShieldCheck,
  Trophy,
  Unlock,
} from "lucide-react";
import { unlockPage, verifyUnlockPage } from "../../analytics/api";
import {
  CopyPageNameButton,
  ManualPostButton,
} from "../../analytics/components/ManualPostButton";
import {
  formatCompactNumber,
  formatRemainingTime,
  openUrlInApp,
} from "../../analytics/components/StatusBadge";
import { fetchContentItems } from "../../content/api";
import { fetchAutoPostTargets, fetchPagePostedHistory } from "../api";
import type { AutoPostTargetPage, RepostSortMode } from "../types";

interface RepostPagesPanelProps {
  onOpenTopViewModal: (pageId: number, pageName: string, sortMode?: RepostSortMode) => void;
  onOpenBulkRepostModal?: (opts: {
    selectionMode: RepostSortMode;
    pageGroupId?: number | null;
  }) => void;
  onOpenDirectContentRepost: (
    pageId: number,
    pageName: string,
    item: {
      id: number;
      title: string;
      caption: string;
      first_chapter_url: string;
      video_path: string;
      posted_count: number;
    },
  ) => void;
}

function PageOwnedPostsDrawer({
  page,
  onRepostContent,
}: {
  page: AutoPostTargetPage;
  onRepostContent: RepostPagesPanelProps["onOpenDirectContentRepost"];
}) {
  const ownedQuery = useQuery({
    queryKey: ["autopost-page-owned-content", page.id],
    queryFn: () => fetchContentItems({ owner_page_id: page.id, limit: 100 }),
  });

  const historyQuery = useQuery({
    queryKey: ["autopost-page-history", page.id],
    queryFn: () => fetchPagePostedHistory(page.id, 30),
  });

  const latestPermalinkByContent = useMemo(() => {
    const map = new Map<number, string>();
    for (const h of historyQuery.data ?? []) {
      if (h.content_item_id && h.permalink_url && !map.has(h.content_item_id)) {
        map.set(h.content_item_id, h.permalink_url);
      }
    }
    return map;
  }, [historyQuery.data]);

  const items = ownedQuery.data?.items ?? [];

  if (ownedQuery.isLoading) {
    return (
      <div className="flex items-center gap-2 px-4 py-4 text-xs text-zinc-400">
        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Đang tải bài đã đăng của Page...
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="px-4 py-4 text-xs text-zinc-500">
        Chưa có video nào thuộc sở hữu của Fanpage này trong Kho Content. Bạn có thể bấm{" "}
        <strong className="text-amber-300">Đăng lại Top View</strong> để chọn &amp; tải các bài Reel cũ từ Facebook về đăng lại.
      </div>
    );
  }

  return (
    <div className="divide-y divide-zinc-800/60 bg-zinc-950/60">
      {items.map((ci) => {
        const permalink = latestPermalinkByContent.get(ci.id);
        return (
          <div
            key={ci.id}
            className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-xs hover:bg-zinc-900/40"
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <Film className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
                <span className="truncate font-medium text-zinc-100">{ci.title}</span>
                <span className="shrink-0 rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                  Đã đăng {ci.posted_count} lần
                </span>
              </div>
              <div className="mt-0.5 line-clamp-1 text-[11px] text-zinc-400">
                {ci.caption || "(Không có caption)"}
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              {permalink && (
                <button
                  type="button"
                  onClick={() => void openUrlInApp(permalink, `${ci.title} · ${page.name}`)}
                  className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 px-2.5 py-1 text-[11px] text-sky-400 hover:bg-zinc-800"
                >
                  Xem Reel <ExternalLink className="h-3 w-3" />
                </button>
              )}
              <button
                type="button"
                onClick={() =>
                  onRepostContent(page.id, page.name, {
                    id: ci.id,
                    title: ci.title,
                    caption: ci.caption,
                    first_chapter_url: ci.first_chapter_url,
                    video_path: ci.video_path,
                    posted_count: ci.posted_count,
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-500"
              >
                <RefreshCw className="h-3 w-3" /> Đăng lại trên Page này
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function RepostPagesPanel({
  onOpenTopViewModal,
  onOpenBulkRepostModal,
  onOpenDirectContentRepost,
}: RepostPagesPanelProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [groupFilter, setGroupFilter] = useState<string>("all");
  const [tokenFilter, setTokenFilter] = useState<string>("all");
  const [minViewsFilter, setMinViewsFilter] = useState<number>(0);
  const [sortBy, setSortBy] = useState<"views_desc" | "delta_24h_desc" | "name_asc">("views_desc");
  const [expandedPageIds, setExpandedPageIds] = useState<number[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  const targetsQuery = useQuery({
    queryKey: ["autopost-targets", null],
    queryFn: () => fetchAutoPostTargets(null),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
  };

  const unlockMutation = useMutation({
    mutationFn: (pageId: number) => unlockPage(pageId),
    onSuccess: () => {
      setNotice("Đã mở khóa Page thành công.");
      invalidate();
    },
  });

  const verifyMutation = useMutation({
    mutationFn: (pageId: number) => verifyUnlockPage(pageId),
    onSuccess: (res) => {
      setNotice(res.message);
      invalidate();
    },
  });

  const pages = targetsQuery.data?.pages ?? [];
  const pageGroups = targetsQuery.data?.page_groups ?? [];
  const tokenOptions = targetsQuery.data?.tokens ?? [];

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = pages.filter((p) => {
      if (groupFilter !== "all") {
        if (groupFilter === "ungrouped" && p.page_group_id !== null) return false;
        if (groupFilter !== "ungrouped" && String(p.page_group_id) !== groupFilter) return false;
      }
      if (tokenFilter !== "all") {
        const tid = Number(tokenFilter);
        const linked = p.linked_token_ids ?? (p.primary_token_id ? [p.primary_token_id] : []);
        if (!linked.includes(tid)) return false;
      }
      if (minViewsFilter > 0 && p.total_reel_views < minViewsFilter) return false;
      if (!q) return true;
      return p.name.toLowerCase().includes(q) || p.fb_page_id.toLowerCase().includes(q);
    });
    return [...list].sort((a, b) => {
      if (sortBy === "views_desc") {
        return b.total_reel_views - a.total_reel_views || a.name.localeCompare(b.name, "vi");
      }
      if (sortBy === "delta_24h_desc") {
        return (
          (b.views_delta_24h ?? 0) - (a.views_delta_24h ?? 0) ||
          b.total_reel_views - a.total_reel_views
        );
      }
      return a.name.localeCompare(b.name, "vi");
    });
  }, [pages, search, groupFilter, tokenFilter, minViewsFilter, sortBy]);

  const toggleExpand = (pid: number) => {
    setExpandedPageIds((prev) =>
      prev.includes(pid) ? prev.filter((id) => id !== pid) : [...prev, pid],
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-1 flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1 max-w-sm">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm Fanpage để đăng lại hoặc xem Top View..."
              className="w-full rounded-xl border border-zinc-800 bg-zinc-900 py-2 pl-8 pr-3 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            />
          </div>
          <select
            value={groupFilter}
            onChange={(e) => setGroupFilter(e.target.value)}
            className="rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-200 outline-none focus:border-indigo-500"
          >
            <option value="all">Tất cả Nhóm Page</option>
            <option value="ungrouped">Chưa phân nhóm</option>
            {pageGroups.map((g) => (
              <option key={g.id} value={String(g.id)}>
                {g.name} ({g.page_count})
              </option>
            ))}
          </select>
          <select
            value={tokenFilter}
            onChange={(e) => setTokenFilter(e.target.value)}
            className="max-w-[200px] rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-200 outline-none focus:border-indigo-500"
          >
            <option value="all">Tất cả Token</option>
            {tokenOptions.map((tok) => (
              <option key={tok.id} value={String(tok.id)}>
                {tok.is_locked ? "[Khóa] " : ""}
                {tok.name} ({tok.page_count})
              </option>
            ))}
          </select>
          <select
            value={String(minViewsFilter)}
            onChange={(e) => setMinViewsFilter(Number(e.target.value) || 0)}
            className="rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-200 outline-none focus:border-indigo-500"
          >
            <option value="0">Tất cả View</option>
            <option value="1000">≥ 1K view</option>
            <option value="10000">≥ 10K view</option>
            <option value="50000">≥ 50K view</option>
            <option value="100000">≥ 100K view</option>
          </select>
          <select
            value={sortBy}
            onChange={(e) =>
              setSortBy(e.target.value as "views_desc" | "delta_24h_desc" | "name_asc")
            }
            className="rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-200 outline-none focus:border-indigo-500"
          >
            <option value="views_desc">View cao → thấp</option>
            <option value="delta_24h_desc">Tăng trưởng 24h</option>
            <option value="name_asc">Tên A → Z</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onOpenBulkRepostModal && (
            <>
              <button
                type="button"
                onClick={() =>
                  onOpenBulkRepostModal({
                    selectionMode: "latest",
                    pageGroupId:
                      groupFilter !== "all" && groupFilter !== "ungrouped"
                        ? Number(groupFilter)
                        : null,
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-500"
              >
                <Clock className="h-3.5 w-3.5" /> Đăng lại bài mới nhất (Hàng loạt)
              </button>
              <button
                type="button"
                onClick={() =>
                  onOpenBulkRepostModal({
                    selectionMode: "top_views",
                    pageGroupId:
                      groupFilter !== "all" && groupFilter !== "ungrouped"
                        ? Number(groupFilter)
                        : null,
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-500"
              >
                <Trophy className="h-3.5 w-3.5" /> Đăng lại Top View (Hàng loạt)
              </button>
            </>
          )}
        </div>
      </div>

      <p className="text-xs text-zinc-400">
        Mỗi video chỉ được đăng lại trên <strong className="text-zinc-200">chính Fanpage sở hữu</strong>.
      </p>

      {notice && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          {notice}
        </div>
      )}

      {targetsQuery.isLoading ? (
        <div className="flex items-center justify-center py-12 text-xs text-zinc-400">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải danh sách Fanpage...
        </div>
      ) : filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 p-8 text-center text-sm text-zinc-400">
          Không tìm thấy Fanpage nào.
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((p) => {
            const expanded = expandedPageIds.includes(p.id);
            return (
              <div
                key={p.id}
                className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50"
              >
                <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => toggleExpand(p.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        toggleExpand(p.id);
                      }
                    }}
                    className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 text-left"
                  >
                    {expanded ? (
                      <ChevronDown className="h-4 w-4 shrink-0 text-zinc-400" />
                    ) : (
                      <ChevronRight className="h-4 w-4 shrink-0 text-zinc-400" />
                    )}
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-semibold text-white">{p.name}</span>
                        <CopyPageNameButton pageName={p.name} size="xs" />
                        {p.page_group_name && (
                          <span
                            className="rounded px-1.5 py-0.5 text-[10px] text-zinc-200"
                            style={{ backgroundColor: `${p.page_group_color || "#52525b"}33` }}
                          >
                            {p.page_group_name}
                          </span>
                        )}
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            p.effective_status === "ready"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : p.effective_status === "locked_post_cooldown"
                                ? "bg-amber-500/15 text-amber-300"
                                : p.effective_status === "locked_post_error"
                                  ? "bg-rose-500/15 text-rose-300"
                                  : "bg-zinc-700/50 text-zinc-300"
                          }`}
                        >
                          {p.effective_label}
                          {p.remaining_minutes ? ` · ${formatRemainingTime(p.remaining_minutes)}` : ""}
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                        <span>{p.reels_count} Reels đã đồng bộ</span>
                        <span className="inline-flex items-center gap-1 text-sky-400">
                          <Eye className="h-3 w-3" /> {formatCompactNumber(p.total_reel_views)} view
                        </span>
                        <span className="text-indigo-300">
                          {p.owned_content_count} bài trong Kho Content Page này
                        </span>
                      </div>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    <ManualPostButton fbPageId={p.fb_page_id} pageName={p.name} showLabel />
                    {p.effective_status === "locked_post_cooldown" && (
                      <button
                        type="button"
                        onClick={() => unlockMutation.mutate(p.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20"
                      >
                        <Unlock className="h-3.5 w-3.5" /> Mở khóa
                      </button>
                    )}
                    {p.effective_status === "locked_post_error" && (
                      <button
                        type="button"
                        onClick={() => verifyMutation.mutate(p.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" /> Kiểm tra lại
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onOpenTopViewModal(p.id, p.name, "latest")}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500/15 px-3 py-2 text-xs font-semibold text-sky-300 ring-1 ring-sky-500/30 hover:bg-sky-500/25"
                    >
                      <Clock className="h-3.5 w-3.5" /> Đăng lại mới nhất
                    </button>
                    <button
                      type="button"
                      onClick={() => onOpenTopViewModal(p.id, p.name, "top_views")}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-amber-500/15 px-3 py-2 text-xs font-semibold text-amber-300 ring-1 ring-amber-500/30 hover:bg-amber-500/25"
                    >
                      <Trophy className="h-3.5 w-3.5" /> Đăng lại Top View
                    </button>
                  </div>
                </div>

                {expanded && (
                  <div className="border-t border-zinc-800/80">
                    <PageOwnedPostsDrawer page={p} onRepostContent={onOpenDirectContentRepost} />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
