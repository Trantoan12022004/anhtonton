import { useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  ArrowDownUp,
  CheckSquare,
  Clapperboard,
  Film,
  FolderKanban,
  Lock,
  Play,
  RotateCcw,
  Search,
  Shuffle,
  Sparkles,
  X,
} from "lucide-react";
import { getBackendBaseUrl } from "../../../shared/api/client";
import {
  VideoPreviewModal,
  formatDuration,
  type VideoFileItem,
} from "../../../shared/components/media";
import { fetchContentItems, fetchContentProjects } from "../../content/api";
import { ContentPagination } from "../../content/components/ContentPagination";
import { ORIGIN_META } from "../../content/constants";
import {
  contentItemToVideoFile,
  type ContentItem,
  type ContentOriginMode,
  type ContentSortBy,
} from "../../content/types";
import type { ContentPickStrategy } from "../types";

export type ComposerContentPickMode = "auto_filter" | "manual";

export interface ComposerContentFilterState {
  pickMode: ComposerContentPickMode;
  pickStrategy: ContentPickStrategy;
  projectId: string;
  originMode: ContentOriginMode | "all";
  presetName: string;
  batchId: string;
  sortBy: ContentSortBy;
  search: string;
  onlyReady: boolean;
}

interface ComposerContentPickerProps {
  selectedPageCount: number;
  selectedContentIds: number[];
  filterState: ComposerContentFilterState;
  onFilterChange: (patch: Partial<ComposerContentFilterState>) => void;
  onSelectedContentIdsChange: (nextIds: number[]) => void;
}

const PICK_STRATEGY_LABELS: Record<ContentPickStrategy, string> = {
  order_asc: "Lần lượt (#1 → #N)",
  newest: "Mới nhất trước",
  oldest: "Cũ nhất trước",
  random: "Ngẫu nhiên trong nhóm",
};

export function ComposerContentPicker({
  selectedPageCount,
  selectedContentIds,
  filterState,
  onFilterChange,
  onSelectedContentIdsChange,
}: ComposerContentPickerProps) {
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8766");
  const [debouncedSearch, setDebouncedSearch] = useState(filterState.search);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(24);
  const [lastClickedId, setLastClickedId] = useState<number | null>(null);
  const [previewState, setPreviewState] = useState<{
    videos: VideoFileItem[];
    index: number;
  } | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedSearch(filterState.search.trim()), 250);
    return () => window.clearTimeout(t);
  }, [filterState.search]);

  useEffect(() => {
    setPage(1);
  }, [
    filterState.projectId,
    filterState.originMode,
    filterState.presetName,
    filterState.batchId,
    filterState.sortBy,
    filterState.onlyReady,
    debouncedSearch,
  ]);

  const projectsQuery = useQuery({
    queryKey: ["content-projects"],
    queryFn: fetchContentProjects,
    staleTime: 15_000,
  });
  const projects = projectsQuery.data ?? [];

  const effectiveSort: ContentSortBy =
    filterState.pickMode === "auto_filter" && filterState.pickStrategy !== "random"
      ? filterState.pickStrategy
      : filterState.sortBy;

  const contentQuery = useQuery({
    queryKey: [
      "autopost-unassigned-content",
      filterState.onlyReady ? "ready" : "ready,queued",
      filterState.projectId,
      filterState.originMode,
      filterState.presetName,
      filterState.batchId,
      effectiveSort,
      debouncedSearch,
      page,
      pageSize,
    ],
    queryFn: () =>
      fetchContentItems({
        status: filterState.onlyReady ? "ready" : "ready,queued",
        unassigned_only: true,
        project_id: filterState.projectId,
        origin_mode: filterState.originMode,
        preset_name: filterState.presetName,
        batch_id: filterState.batchId,
        sort_by: effectiveSort,
        search: debouncedSearch || undefined,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      }),
    placeholderData: keepPreviousData,
  });

  const data = contentQuery.data;
  const pageItems = data?.items ?? [];
  const totalFiltered = data?.total_filtered ?? pageItems.length;
  const totalPages = Math.max(1, Math.ceil(totalFiltered / pageSize));
  const readyOnPage = useMemo(() => pageItems.filter((ci) => ci.status === "ready"), [pageItems]);
  const queuedOnPageCount = pageItems.length - readyOnPage.length;
  const presets = data?.presets ?? [];
  const batches = data?.batches ?? [];

  // Remove any ID on the current page that transitioned out of "ready" (e.g. locked into a campaign)
  useEffect(() => {
    if (pageItems.length === 0) return;
    const lockedIdsOnPage = new Set(
      pageItems.filter((ci) => ci.status !== "ready").map((ci) => ci.id),
    );
    if (lockedIdsOnPage.size === 0) return;
    const filtered = selectedContentIds.filter((id) => !lockedIdsOnPage.has(id));
    if (filtered.length !== selectedContentIds.length) {
      onSelectedContentIdsChange(filtered);
    }
  }, [pageItems, selectedContentIds, onSelectedContentIdsChange]);

  const playableVideos = useMemo(() => {
    const list: { id: number; video: VideoFileItem }[] = [];
    for (const item of pageItems) {
      const vf = contentItemToVideoFile(item);
      if (vf) list.push({ id: item.id, video: vf });
    }
    return list;
  }, [pageItems]);

  const openPreview = (item: ContentItem) => {
    const idx = playableVideos.findIndex((p) => p.id === item.id);
    if (idx === -1) return;
    setPreviewState({ videos: playableVideos.map((p) => p.video), index: idx });
  };

  const toggleItem = (ci: ContentItem, shiftKey = false) => {
    if (ci.status !== "ready") return;
    if (filterState.pickMode !== "manual") {
      onFilterChange({ pickMode: "manual" });
    }
    if (shiftKey && lastClickedId !== null) {
      const idsOrder = readyOnPage.map((x) => x.id);
      const fromIdx = idsOrder.indexOf(lastClickedId);
      const toIdx = idsOrder.indexOf(ci.id);
      if (fromIdx !== -1 && toIdx !== -1) {
        const start = Math.min(fromIdx, toIdx);
        const end = Math.max(fromIdx, toIdx);
        const range = idsOrder.slice(start, end + 1);
        onSelectedContentIdsChange(Array.from(new Set([...selectedContentIds, ...range])));
        setLastClickedId(ci.id);
        return;
      }
    }
    const exists = selectedContentIds.includes(ci.id);
    onSelectedContentIdsChange(
      exists
        ? selectedContentIds.filter((id) => id !== ci.id)
        : [...selectedContentIds, ci.id],
    );
    setLastClickedId(ci.id);
  };

  const handleAutoPickMatchingPageCount = async () => {
    const needed = Math.max(selectedPageCount, 1);
    onFilterChange({ pickMode: "manual" });
    if (readyOnPage.length >= needed) {
      onSelectedContentIdsChange(readyOnPage.slice(0, needed).map((ci) => ci.id));
      return;
    }
    // Fetch up to `needed` matching ready items from server so we aren't limited by current page size
    const res = await fetchContentItems({
      status: "ready",
      unassigned_only: true,
      project_id: filterState.projectId,
      origin_mode: filterState.originMode,
      preset_name: filterState.presetName,
      batch_id: filterState.batchId,
      sort_by: filterState.sortBy,
      search: debouncedSearch || undefined,
      limit: Math.min(needed, 500),
      offset: 0,
    });
    onSelectedContentIdsChange(res.items.slice(0, needed).map((ci) => ci.id));
  };

  const handleSelectCurrentPage = () => {
    onFilterChange({ pickMode: "manual" });
    const pageReadyIds = readyOnPage.map((ci) => ci.id);
    const allSelected =
      pageReadyIds.length > 0 && pageReadyIds.every((id) => selectedContentIds.includes(id));
    if (allSelected) {
      const pageSet = new Set(pageReadyIds);
      onSelectedContentIdsChange(selectedContentIds.filter((id) => !pageSet.has(id)));
    } else {
      onSelectedContentIdsChange(Array.from(new Set([...selectedContentIds, ...pageReadyIds])));
    }
  };

  const hasFilters =
    filterState.projectId !== "all" ||
    filterState.originMode !== "all" ||
    filterState.presetName !== "all" ||
    filterState.batchId !== "all" ||
    filterState.search.trim().length > 0;

  const activeProject = projects.find((p) => String(p.id) === filterState.projectId);

  return (
    <div className="flex flex-col rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
          <Clapperboard className="h-4 w-4 text-emerald-400" />
          Bước 2. Chọn Content ({totalFiltered} phù hợp
          {filterState.pickMode === "manual"
            ? ` · ${selectedContentIds.length} đã chọn`
            : " · tự động"}
          )
        </div>

        {/* Mode Switcher */}
        <div className="inline-flex items-center rounded-lg border border-zinc-800 bg-zinc-950 p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => onFilterChange({ pickMode: "auto_filter" })}
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
              filterState.pickMode === "auto_filter"
                ? "bg-emerald-600 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <Sparkles className="h-3 w-3" />
            Tự động theo phân loại
          </button>
          <button
            type="button"
            onClick={() => onFilterChange({ pickMode: "manual" })}
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
              filterState.pickMode === "manual"
                ? "bg-indigo-600 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <CheckSquare className="h-3 w-3" />
            Chọn thủ công ({selectedContentIds.length})
          </button>
        </div>
      </div>

      {/* Mode Explanation & Quick Controls */}
      {filterState.pickMode === "auto_filter" ? (
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-200">
          <div className="min-w-0">
            <span>
              Tự động ghép <strong className="text-white">{selectedPageCount || "N"}</strong> video{" "}
              <strong>Sẵn sàng</strong> thuộc{" "}
              <strong className="text-white">
                {filterState.projectId === "all"
                  ? "Mọi dự án"
                  : filterState.projectId === "unassigned"
                    ? "Chưa phân loại"
                    : `Dự án "${activeProject?.name ?? `#${filterState.projectId}`}"`}
              </strong>
              {filterState.originMode !== "all"
                ? ` · ${ORIGIN_META[filterState.originMode].label}`
                : ""}
              {filterState.presetName !== "all" ? ` · Preset ${filterState.presetName}` : ""}
              {filterState.batchId !== "all" ? ` · Batch ${filterState.batchId}` : ""}.
            </span>
          </div>
          <div className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-zinc-950/80 px-2 py-1">
            {filterState.pickStrategy === "random" ? (
              <Shuffle className="h-3 w-3 text-emerald-400" />
            ) : (
              <ArrowDownUp className="h-3 w-3 text-emerald-400" />
            )}
            <select
              value={filterState.pickStrategy}
              onChange={(e) =>
                onFilterChange({ pickStrategy: e.target.value as ContentPickStrategy })
              }
              className="bg-transparent text-[11px] font-medium text-emerald-100 focus:outline-none"
              title="Thứ tự lấy video tự động trong nhóm phân loại này"
            >
              {(Object.keys(PICK_STRATEGY_LABELS) as ContentPickStrategy[]).map((k) => (
                <option key={k} value={k} className="bg-zinc-900">
                  Lấy: {PICK_STRATEGY_LABELS[k]}
                </option>
              ))}
            </select>
          </div>
        </div>
      ) : (
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-3 py-2 text-[11px] text-indigo-200">
          <span>
            Click chọn từng video bên dưới (<strong>Shift+Click</strong> chọn dải · giữ lựa chọn qua các trang).
          </span>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => void handleAutoPickMatchingPageCount()}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600/25 px-2.5 py-1 font-medium text-emerald-200 hover:bg-emerald-600/40"
            >
              <Sparkles className="h-3 w-3" /> Chọn khớp {selectedPageCount || 1} Page
            </button>
            <button
              type="button"
              onClick={handleSelectCurrentPage}
              className="rounded-lg border border-indigo-500/40 bg-zinc-950/70 px-2 py-1 text-indigo-200 hover:bg-zinc-900"
            >
              Chọn trang này
            </button>
            {selectedContentIds.length > 0 && (
              <button
                type="button"
                onClick={() => onSelectedContentIdsChange([])}
                className="rounded-lg px-2 py-1 text-zinc-400 hover:text-white"
              >
                Bỏ chọn ({selectedContentIds.length})
              </button>
            )}
          </div>
        </div>
      )}

      {/* Project Quick Chips */}
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        <span className="inline-flex items-center gap-1 text-[11px] text-zinc-500">
          <FolderKanban className="h-3 w-3 text-indigo-400" />
          Dự án:
        </span>
        <button
          type="button"
          onClick={() => onFilterChange({ projectId: "all" })}
          className={`rounded-lg px-2 py-0.5 text-[11px] font-medium transition ${
            filterState.projectId === "all"
              ? "bg-indigo-600 text-white"
              : "border border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
          }`}
        >
          Tất cả
        </button>
        <button
          type="button"
          onClick={() => onFilterChange({ projectId: "unassigned" })}
          className={`rounded-lg px-2 py-0.5 text-[11px] font-medium transition ${
            filterState.projectId === "unassigned"
              ? "bg-zinc-700 text-white"
              : "border border-zinc-800 bg-zinc-950 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
          }`}
        >
          Chưa phân loại
        </button>
        {projects.map((proj) => {
          const active = filterState.projectId === String(proj.id);
          return (
            <button
              key={proj.id}
              type="button"
              onClick={() => onFilterChange({ projectId: String(proj.id) })}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-0.5 text-[11px] font-medium transition ${
                active
                  ? "border-indigo-500/70 bg-indigo-500/20 text-white"
                  : "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
              }`}
            >
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: proj.color || "#6366F1" }}
              />
              <span>{proj.name}</span>
              <span className="text-[10px] text-zinc-500">({proj.item_count})</span>
            </button>
          );
        })}
      </div>

      {/* Classification Filter Controls */}
      <div className="mt-2.5 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[160px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={filterState.search}
              onChange={(e) => onFilterChange({ search: e.target.value })}
              placeholder="Tìm tiêu đề truyện, caption, preset, tên file..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-7 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            />
            {filterState.search && (
              <button
                type="button"
                onClick={() => onFilterChange({ search: "" })}
                className="absolute right-2 top-1.5 text-zinc-500 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-400">
            <input
              type="checkbox"
              checked={filterState.onlyReady}
              onChange={(e) => onFilterChange({ onlyReady: e.target.checked })}
              className="accent-emerald-500"
            />
            Chỉ Sẵn sàng
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <select
            value={filterState.originMode}
            onChange={(e) =>
              onFilterChange({ originMode: e.target.value as ContentOriginMode | "all" })
            }
            className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
          >
            <option value="all">Mọi nguồn tạo</option>
            <option value="option2_auto">Kiểu 1 · Auto Reels</option>
            <option value="type2_caption_only">Kiểu 2 · Đã gắn Video</option>
            <option value="option1_batch">Batch Preset</option>
            <option value="manual">Thủ công</option>
          </select>

          {presets.length > 0 && (
            <select
              value={filterState.presetName}
              onChange={(e) => onFilterChange({ presetName: e.target.value })}
              className="max-w-[145px] rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
            >
              <option value="all">Mọi Preset</option>
              {presets.map((p) => (
                <option key={p} value={p}>
                  Preset: {p}
                </option>
              ))}
            </select>
          )}

          {batches.length > 0 && (
            <select
              value={filterState.batchId}
              onChange={(e) => onFilterChange({ batchId: e.target.value })}
              className="max-w-[140px] rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
            >
              <option value="all">Mọi Lô (Batch)</option>
              {batches.map((b) => (
                <option key={b} value={b}>
                  Batch: {b}
                </option>
              ))}
            </select>
          )}

          {filterState.pickMode === "manual" && (
            <select
              value={filterState.sortBy}
              onChange={(e) => onFilterChange({ sortBy: e.target.value as ContentSortBy })}
              className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
            >
              <option value="order_asc">Thứ tự #1 → #N</option>
              <option value="newest">Mới nhất trước</option>
              <option value="oldest">Cũ nhất trước</option>
              <option value="title_asc">Tên A → Z</option>
              <option value="title_desc">Tên Z → A</option>
            </select>
          )}

          {hasFilters && (
            <button
              type="button"
              onClick={() =>
                onFilterChange({
                  projectId: "all",
                  originMode: "all",
                  presetName: "all",
                  batchId: "all",
                  search: "",
                })
              }
              className="ml-auto inline-flex items-center gap-1 rounded-lg border border-amber-500/35 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-200 hover:bg-amber-500/20"
            >
              <RotateCcw className="h-3 w-3" />
              Đặt lại
            </button>
          )}
        </div>
      </div>

      {/* Content List with Mini Thumbnails */}
      <div className="mt-3 max-h-80 space-y-1.5 overflow-y-auto pr-1">
        {contentQuery.isLoading && !data ? (
          <div className="py-8 text-center text-xs text-zinc-500">Đang tải Kho Content...</div>
        ) : pageItems.length === 0 ? (
          <div className="py-8 text-center text-xs text-zinc-500">
            Không có video chưa gán Page nào khớp bộ lọc hiện tại.
          </div>
        ) : (
          pageItems.map((ci) => {
            const isQueued = ci.status === "queued";
            const checked =
              filterState.pickMode === "manual" && !isQueued && selectedContentIds.includes(ci.id);
            const thumbSrc = ci.thumbnail_url ? `${backendBaseUrl}${ci.thumbnail_url}` : null;
            const og = ORIGIN_META[ci.origin_mode];

            return (
              <div
                key={ci.id}
                onClick={(e) => {
                  if (!isQueued) toggleItem(ci, e.shiftKey);
                }}
                title={
                  isQueued
                    ? `Content đang chờ đăng${ci.active_campaign_name ? ` trong chiến dịch "${ci.active_campaign_name}"` : ""}`
                    : undefined
                }
                className={`flex items-center gap-2.5 rounded-xl border px-2.5 py-2 text-xs transition ${
                  isQueued
                    ? "cursor-not-allowed border-violet-500/30 bg-violet-950/15 opacity-65"
                    : checked
                      ? "cursor-pointer border-emerald-500/70 bg-emerald-500/10"
                      : "cursor-pointer border-zinc-800/80 bg-zinc-950/60 hover:border-zinc-700"
                }`}
              >
                {filterState.pickMode === "manual" && (
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={isQueued}
                    onChange={() => {}}
                    className="h-3.5 w-3.5 shrink-0 accent-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
                  />
                )}

                {/* Mini Preview Thumbnail */}
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    openPreview(ci);
                  }}
                  title="Bấm xem thử video"
                  className="group/th relative h-12 w-8 shrink-0 overflow-hidden rounded-md border border-zinc-800 bg-zinc-950"
                >
                  {thumbSrc && ci.video_exists ? (
                    <img
                      src={thumbSrc}
                      alt={ci.title}
                      loading="lazy"
                      decoding="async"
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center text-zinc-600">
                      <Film className="h-3.5 w-3.5" />
                    </div>
                  )}
                  <div className="absolute inset-0 flex items-center justify-center bg-black/35 opacity-0 transition group-hover/th:opacity-100">
                    <Play className="h-3 w-3 fill-white text-white" />
                  </div>
                </button>

                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="truncate font-medium text-zinc-100">{ci.title}</span>
                    <div className="flex shrink-0 items-center gap-1">
                      {isQueued && (
                        <span className="inline-flex items-center gap-0.5 rounded border border-violet-500/40 bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-medium text-violet-300">
                          <Lock className="h-2.5 w-2.5" /> Đang chờ
                        </span>
                      )}
                      {ci.project_name && (
                        <span className="inline-flex items-center gap-1 rounded border border-zinc-800 bg-zinc-900 px-1.5 py-0.5 text-[10px] text-zinc-300">
                          <span
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ backgroundColor: ci.project_color || "#6366F1" }}
                          />
                          {ci.project_name}
                        </span>
                      )}
                      {ci.preset_name && (
                        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-indigo-300">
                          {ci.preset_name}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="mt-0.5 line-clamp-1 text-[11px] text-zinc-400">
                    {isQueued && ci.active_campaign_name
                      ? `Đang nằm trong chiến dịch: ${ci.active_campaign_name}`
                      : ci.caption || "(Chưa có caption)"}
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] text-zinc-500">
                    <span className={`rounded border px-1 py-0 text-[9px] ${og.badgeClass}`}>
                      {og.label}
                    </span>
                    <span className="inline-flex items-center gap-1 truncate">
                      <Film className="h-2.5 w-2.5" /> {ci.video_filename}
                    </span>
                    {ci.video_duration_seconds !== null && (
                      <span>· {formatDuration(ci.video_duration_seconds)}</span>
                    )}
                    {ci.first_chapter_url && (
                      <span className="text-emerald-400/85">• Link Ch.1</span>
                    )}
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Compact Pagination for Composer */}
      {totalFiltered > 0 && (
        <div className="mt-2.5">
          <ContentPagination
            compact
            page={page}
            pageSize={pageSize}
            totalPages={totalPages}
            totalFiltered={totalFiltered}
            isFetching={contentQuery.isFetching}
            pageSizeOptions={[24, 48, 100]}
            onPageChange={setPage}
            onPageSizeChange={(next) => {
              setPageSize(next);
              setPage(1);
            }}
          />
          {queuedOnPageCount > 0 && (
            <div className="mt-1 text-[10px] text-violet-300/80">
              Trang này có {queuedOnPageCount} mục đang khóa ở chiến dịch khác.
            </div>
          )}
        </div>
      )}

      {previewState && (
        <VideoPreviewModal
          videos={previewState.videos}
          currentIndex={previewState.index}
          backendBaseUrl={backendBaseUrl}
          onChangeIndex={(nextIdx) =>
            setPreviewState((prev) => (prev ? { ...prev, index: nextIdx } : null))
          }
          onClose={() => setPreviewState(null)}
        />
      )}
    </div>
  );
}
