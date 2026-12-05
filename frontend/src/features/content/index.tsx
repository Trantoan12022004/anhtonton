import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Archive,
  BookOpen,
  Check,
  CheckCircle2,
  Clapperboard,
  Copy,
  ExternalLink,
  Film,
  FolderOpen,
  FolderPlus,
  LayoutGrid,
  Link2,
  List,
  Loader2,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Sparkles,
  Trash2,
  Video,
  X,
} from "lucide-react";
import { getBackendBaseUrl } from "../../shared/api/client";
import {
  VideoPreviewModal,
  formatDuration,
  formatFileSize,
  type VideoFileItem,
} from "../../shared/components/media";
import {
  attachVideosToSource,
  bulkDeleteContentItems,
  bulkUpdateContentStatus,
  deleteContentItem,
  deleteContentSource,
  fetchContentItems,
  fetchContentSources,
  openUrlInAppBrowser,
  updateContentItem,
  updateContentSource,
} from "./api";
import { ContentCreateModal } from "./components/ContentCreateModal";
import { ContentEditModal } from "./components/ContentEditModal";
import {
  contentItemOriginalToVideoFile,
  contentItemToVideoFile,
  contentSourceSampleToVideoFile,
  type ContentItem,
  type ContentOriginMode,
  type ContentSource,
  type ContentSourceStatus,
  type ContentStatus,
  type UnifiedContentEntry,
  type UnifiedContentStatusFilter,
} from "./types";

const ITEM_STATUS_META: Record<
  ContentStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  ready: {
    label: "Sẵn sàng",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    dotClass: "bg-emerald-400",
  },
  used: {
    label: "Đã dùng",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-300",
    dotClass: "bg-sky-400",
  },
  archived: {
    label: "Lưu trữ",
    badgeClass: "border-zinc-700 bg-zinc-800/80 text-zinc-400",
    dotClass: "bg-zinc-500",
  },
};

const SOURCE_STATUS_META: Record<
  ContentSourceStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  waiting_video: {
    label: "Chưa có video",
    badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    dotClass: "bg-amber-400",
  },
  ready: {
    label: "Sẵn sàng",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    dotClass: "bg-emerald-400",
  },
  used: {
    label: "Đã dùng",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-300",
    dotClass: "bg-sky-400",
  },
  archived: {
    label: "Lưu trữ",
    badgeClass: "border-zinc-700 bg-zinc-800/80 text-zinc-400",
    dotClass: "bg-zinc-500",
  },
};

const ORIGIN_META: Record<ContentOriginMode, { label: string; badgeClass: string }> = {
  option1_batch: {
    label: "Batch Preset",
    badgeClass: "border-fuchsia-500/35 bg-fuchsia-500/15 text-fuchsia-300",
  },
  option2_auto: {
    label: "Kiểu 1 · Auto Reels",
    badgeClass: "border-amber-500/35 bg-amber-500/15 text-amber-300",
  },
  type2_caption_only: {
    label: "Kiểu 2 · Chờ Video",
    badgeClass: "border-emerald-500/35 bg-emerald-500/15 text-emerald-300",
  },
  manual: {
    label: "Thủ công",
    badgeClass: "border-zinc-700 bg-zinc-800/70 text-zinc-300",
  },
};

export function ContentWarehouseModule() {
  const queryClient = useQueryClient();
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8765");

  const [statusFilter, setStatusFilter] = useState<UnifiedContentStatusFilter>("all");
  const [originFilter, setOriginFilter] = useState<ContentOriginMode | "all">("all");
  const [presetFilter, setPresetFilter] = useState<string>("all");
  const [batchFilter, setBatchFilter] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [viewMode, setViewMode] = useState<"grid" | "table">("grid");

  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [editingItem, setEditingItem] = useState<ContentItem | null>(null);
  const [editingSource, setEditingSource] = useState<ContentSource | null>(null);
  const [sourceTitleDraft, setSourceTitleDraft] = useState("");
  const [sourceCaptionDraft, setSourceCaptionDraft] = useState("");
  const [sourceLinkDraft, setSourceLinkDraft] = useState("");
  const [sourceSampleDraft, setSourceSampleDraft] = useState("");

  // Attach Video Modal for Option 2 Kiểu 2
  const [attachingSource, setAttachingSource] = useState<ContentSource | null>(null);
  const [attachPathsText, setAttachPathsText] = useState("");
  const [attachPresetLabel, setAttachPresetLabel] = useState("");

  const [deleteDialog, setDeleteDialog] = useState<{
    mode: "single_item" | "bulk_items" | "single_source";
    item?: ContentItem;
    source?: ContentSource;
    ids: number[];
  } | null>(null);
  const [deletePhysicalFile, setDeletePhysicalFile] = useState(false);

  const [previewState, setPreviewState] = useState<{
    videos: VideoFileItem[];
    index: number;
  } | null>(null);

  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);
  }, []);

  const itemsQuery = useQuery({
    queryKey: [
      "content-items",
      statusFilter,
      originFilter,
      presetFilter,
      batchFilter,
      search,
    ],
    queryFn: () =>
      fetchContentItems({
        status: statusFilter === "waiting_video" ? "all" : statusFilter,
        origin_mode: originFilter,
        preset_name: presetFilter,
        batch_id: batchFilter,
        search,
      }),
  });

  const sourcesQuery = useQuery({
    queryKey: ["content-sources", search],
    queryFn: () => fetchContentSources({ status: "all", search }),
  });

  const itemsData = itemsQuery.data;
  const items = statusFilter === "waiting_video" ? [] : (itemsData?.items ?? []);
  const allSources = sourcesQuery.data?.sources ?? [];

  // Zero-video Option 2 Kiểu 2 packages live directly inside this unified list
  const zeroVideoSources = useMemo(
    () => allSources.filter((src) => src.video_count === 0),
    [allSources],
  );

  const filteredWaitingSources = useMemo(() => {
    if (presetFilter !== "all" || batchFilter !== "all") {
      return [];
    }
    return zeroVideoSources.filter((src) => {
      if (originFilter !== "all" && src.origin_mode !== originFilter) {
        return false;
      }
      if (statusFilter === "ready") {
        return false;
      }
      if (statusFilter !== "all" && src.status !== statusFilter) {
        return false;
      }
      return true;
    });
  }, [zeroVideoSources, originFilter, presetFilter, batchFilter, statusFilter]);

  const unifiedEntries = useMemo<UnifiedContentEntry[]>(() => {
    const merged: UnifiedContentEntry[] = [
      ...items.map(
        (item): UnifiedContentEntry => ({
          kind: "item",
          key: `item-${item.id}`,
          createdAt: item.created_at,
          item,
        }),
      ),
      ...filteredWaitingSources.map(
        (source): UnifiedContentEntry => ({
          kind: "waiting_source",
          key: `source-${source.id}`,
          createdAt: source.created_at,
          source,
        }),
      ),
    ];
    merged.sort(
      (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime(),
    );
    return merged;
  }, [items, filteredWaitingSources]);

  const summary = useMemo(() => {
    const base = itemsData?.summary ?? {
      total: 0,
      ready_count: 0,
      used_count: 0,
      archived_count: 0,
      option1_count: 0,
      option2_count: 0,
      type2_count: 0,
      manual_count: 0,
      waiting_sources_count: 0,
    };
    const zeroWaiting = zeroVideoSources.filter((s) => s.status === "waiting_video").length;
    const zeroUsed = zeroVideoSources.filter((s) => s.status === "used").length;
    const zeroArchived = zeroVideoSources.filter((s) => s.status === "archived").length;
    return {
      total: base.total + zeroVideoSources.length,
      ready_count: base.ready_count,
      waiting_count: Math.max(base.waiting_sources_count, zeroWaiting),
      used_count: base.used_count + zeroUsed,
      archived_count: base.archived_count + zeroArchived,
      option1_count: base.option1_count,
      option2_count: base.option2_count,
      type2_count: base.type2_count + zeroVideoSources.length,
    };
  }, [itemsData?.summary, zeroVideoSources]);

  // Keep selection aligned with currently visible ContentItems
  useEffect(() => {
    const visibleSet = new Set(items.map((it) => it.id));
    setSelectedIds((prev) => prev.filter((id) => visibleSet.has(id)));
  }, [items]);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["content-items"] });
    void queryClient.invalidateQueries({ queryKey: ["content-sources"] });
  };

  const quickItemStatusMutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: ContentStatus }) =>
      updateContentItem(id, { status }),
    onSuccess: (updated) => {
      invalidate();
      setBanner({
        tone: "ok",
        text: `Đã chuyển '${updated.title}' sang '${ITEM_STATUS_META[updated.status].label}'.`,
      });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const quickSourceStatusMutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: ContentSourceStatus }) =>
      updateContentSource(id, { status }),
    onSuccess: (updated) => {
      invalidate();
      setBanner({
        tone: "ok",
        text: `Đã chuyển '${updated.title}' sang '${SOURCE_STATUS_META[updated.status].label}'.`,
      });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const saveSourceMutation = useMutation({
    mutationFn: async () => {
      if (!editingSource) throw new Error("Thiếu thông tin gói nguồn.");
      return updateContentSource(editingSource.id, {
        title: sourceTitleDraft.trim(),
        caption: sourceCaptionDraft,
        first_chapter_url: sourceLinkDraft.trim(),
        sample_video_path: sourceSampleDraft.trim() || null,
        sync_children_caption: true,
      });
    },
    onSuccess: (updated) => {
      setEditingSource(null);
      invalidate();
      setBanner({ tone: "ok", text: `Đã cập nhật '${updated.title}'.` });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const attachMutation = useMutation({
    mutationFn: ({
      sourceId,
      paths,
      presetName,
    }: {
      sourceId: number;
      paths: string[];
      presetName?: string;
    }) => attachVideosToSource(sourceId, paths, presetName || null),
    onSuccess: (res) => {
      setAttachingSource(null);
      setAttachPathsText("");
      setAttachPresetLabel("");
      setBanner({ tone: "ok", text: res.message });
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const bulkStatusMutation = useMutation({
    mutationFn: ({ ids, status }: { ids: number[]; status: ContentStatus }) =>
      bulkUpdateContentStatus(ids, status),
    onSuccess: (res, vars) => {
      setBanner({
        tone: "ok",
        text: `Đã chuyển ${res.affected_count} mục sang '${ITEM_STATUS_META[vars.status].label}'.`,
      });
      setSelectedIds([]);
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const confirmDeleteMutation = useMutation({
    mutationFn: async () => {
      if (!deleteDialog) return null;
      if (deleteDialog.mode === "single_item" && deleteDialog.item) {
        return deleteContentItem(deleteDialog.item.id, deletePhysicalFile);
      }
      if (deleteDialog.mode === "single_source" && deleteDialog.source) {
        return deleteContentSource(deleteDialog.source.id, {
          deleteChildren: false,
          deleteSampleFile: deletePhysicalFile,
        });
      }
      return bulkDeleteContentItems(deleteDialog.ids, deletePhysicalFile);
    },
    onSuccess: (res) => {
      if (res) {
        const fileNote =
          res.deleted_files_count > 0
            ? ` (đã xóa kèm ${res.deleted_files_count} file video trên ổ cứng)`
            : "";
        setBanner({
          tone: "ok",
          text: `Đã xóa ${res.affected_count} mục Content${fileNote}.`,
        });
      }
      setDeleteDialog(null);
      setDeletePhysicalFile(false);
      setSelectedIds([]);
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const playableVideos = useMemo(() => {
    const list: { itemId: number; video: VideoFileItem }[] = [];
    for (const item of items) {
      const vf = contentItemToVideoFile(item);
      if (vf) list.push({ itemId: item.id, video: vf });
    }
    return list;
  }, [items]);

  const openRenderedVideoPreview = (item: ContentItem) => {
    const idx = playableVideos.findIndex((entry) => entry.itemId === item.id);
    if (idx === -1) {
      setBanner({
        tone: "error",
        text: `Không tìm thấy file video đã render tại đường dẫn: ${item.video_path}`,
      });
      return;
    }
    setPreviewState({
      videos: playableVideos.map((entry) => entry.video),
      index: idx,
    });
  };

  const openOriginalVideoForItem = (item: ContentItem) => {
    const orig = contentItemOriginalToVideoFile(item);
    if (!orig) {
      setBanner({
        tone: "error",
        text: "Mục này chưa có file video gốc trên máy.",
      });
      return;
    }
    setPreviewState({ videos: [orig], index: 0 });
  };

  const openOriginalVideoForSource = (src: ContentSource) => {
    const sample = contentSourceSampleToVideoFile(src);
    if (!sample) {
      setBanner({
        tone: "error",
        text: "Mục này chưa có file video gốc trên máy.",
      });
      return;
    }
    setPreviewState({ videos: [sample], index: 0 });
  };

  const handleQuickPickAttachVideos = async (src: ContentSource) => {
    if (window.desktopApi?.selectVideoFiles) {
      const picked = await window.desktopApi.selectVideoFiles();
      if (picked.length > 0) {
        attachMutation.mutate({ sourceId: src.id, paths: picked });
        return;
      }
      return;
    }
    setAttachingSource(src);
    setAttachPathsText("");
    setAttachPresetLabel("");
  };

  const handleOpenSourceEdit = (src: ContentSource) => {
    setEditingSource(src);
    setSourceTitleDraft(src.title);
    setSourceCaptionDraft(src.caption);
    setSourceLinkDraft(src.first_chapter_url);
    setSourceSampleDraft(src.sample_video_path ?? "");
  };

  const handleCopy = async (text: string, key: string, label: string) => {
    if (!text) return;
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setBanner({ tone: "ok", text: `Đã copy ${label} vào clipboard.` });
    window.setTimeout(() => setCopiedKey(null), 1500);
  };

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const toggleSelectAll = () => {
    if (selectedIds.length === items.length && items.length > 0) {
      setSelectedIds([]);
    } else {
      setSelectedIds(items.map((it) => it.id));
    }
  };

  const isLoading = itemsQuery.isLoading || sourcesQuery.isLoading;
  const isFetching = itemsQuery.isFetching || sourcesQuery.isFetching;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-semibold tracking-tight text-white">
            <Clapperboard className="h-6 w-6 text-indigo-400" />
            Kho Content
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Quản lý tập trung tất cả video đã biên tập, gói chờ gắn video, video gốc đối chiếu, caption và Link Chương 1.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => invalidate()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Làm mới
          </button>
          <button
            type="button"
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            Thêm Content
          </button>
        </div>
      </div>

      {/* Banner */}
      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/35 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="opacity-70 hover:opacity-100"
          >
            Đóng
          </button>
        </div>
      )}

      {/* Unified KPI Summary Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <SummaryCard
          label="Tổng Content"
          count={summary.total}
          sub={`${summary.option2_count} Kiểu 1 · ${summary.type2_count} Kiểu 2 · ${summary.option1_count} Batch`}
          active={statusFilter === "all"}
          accent="indigo"
          onClick={() => setStatusFilter("all")}
        />
        <SummaryCard
          label="Sẵn sàng đăng"
          count={summary.ready_count}
          sub="Đã có video · Chưa dùng"
          active={statusFilter === "ready"}
          accent="emerald"
          onClick={() => setStatusFilter(statusFilter === "ready" ? "all" : "ready")}
        />
        <SummaryCard
          label="Chưa có video"
          count={summary.waiting_count}
          sub="Kiểu 2 · Chờ gắn video"
          active={statusFilter === "waiting_video"}
          accent="amber"
          onClick={() =>
            setStatusFilter(statusFilter === "waiting_video" ? "all" : "waiting_video")
          }
        />
        <SummaryCard
          label="Đã sử dụng"
          count={summary.used_count}
          sub="Đã đăng hoặc đánh dấu dùng"
          active={statusFilter === "used"}
          accent="sky"
          onClick={() => setStatusFilter(statusFilter === "used" ? "all" : "used")}
        />
        <SummaryCard
          label="Lưu trữ"
          count={summary.archived_count}
          sub="Đã cất kho"
          active={statusFilter === "archived"}
          accent="zinc"
          onClick={() => setStatusFilter(statusFilter === "archived" ? "all" : "archived")}
        />
      </div>

      {/* Filter & View Bar */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tìm theo tên video, tiêu đề, caption, link chương 1, preset..."
            className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <select
          value={originFilter}
          onChange={(e) => setOriginFilter(e.target.value as ContentOriginMode | "all")}
          className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
        >
          <option value="all">Mọi nguồn</option>
          <option value="option2_auto">Kiểu 1 · Auto Reels</option>
          <option value="type2_caption_only">Kiểu 2 · Chờ gắn Video</option>
          <option value="option1_batch">Batch Preset</option>
          <option value="manual">Thủ công</option>
        </select>

        {(itemsData?.presets.length ?? 0) > 0 && (
          <select
            value={presetFilter}
            onChange={(e) => setPresetFilter(e.target.value)}
            className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Mọi Preset</option>
            {itemsData!.presets.map((p) => (
              <option key={p} value={p}>
                Preset: {p}
              </option>
            ))}
          </select>
        )}

        {(itemsData?.batches.length ?? 0) > 0 && (
          <select
            value={batchFilter}
            onChange={(e) => setBatchFilter(e.target.value)}
            className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Mọi Lô (Batch)</option>
            {itemsData!.batches.map((b) => (
              <option key={b} value={b}>
                Batch: {b}
              </option>
            ))}
          </select>
        )}

        <div className="ml-auto flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
          <button
            type="button"
            onClick={() => setViewMode("grid")}
            title="Hiển thị dạng thẻ"
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition ${
              viewMode === "grid"
                ? "bg-indigo-600 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            Thẻ
          </button>
          <button
            type="button"
            onClick={() => setViewMode("table")}
            title="Hiển thị dạng bảng"
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition ${
              viewMode === "table"
                ? "bg-indigo-600 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <List className="h-3.5 w-3.5" />
            Bảng
          </button>
        </div>
      </div>

      {/* Bulk Action Bar */}
      {selectedIds.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-500/40 bg-indigo-500/10 px-4 py-2.5 text-xs">
          <div className="flex items-center gap-3">
            <label className="flex cursor-pointer items-center gap-2 font-medium text-indigo-200">
              <input
                type="checkbox"
                checked={selectedIds.length === items.length && items.length > 0}
                onChange={toggleSelectAll}
                className="h-3.5 w-3.5 rounded border-indigo-400 bg-zinc-950 text-indigo-600"
              />
              Đã chọn {selectedIds.length} / {items.length} video
            </label>
            <button
              type="button"
              onClick={() => setSelectedIds([])}
              className="text-zinc-400 hover:text-white"
            >
              Bỏ chọn
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                const paths = items
                  .filter((it) => selectedIds.includes(it.id) && it.video_path)
                  .map((it) => it.video_path);
                if (paths.length > 0) {
                  void handleCopy(
                    paths.join("\n"),
                    "bulk-vpaths",
                    `${paths.length} đường dẫn video`,
                  );
                }
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1.5 text-indigo-200 hover:bg-indigo-500/25"
            >
              {copiedKey === "bulk-vpaths" ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              Copy đường dẫn ({selectedIds.length})
            </button>
            <button
              type="button"
              disabled={bulkStatusMutation.isPending}
              onClick={() => bulkStatusMutation.mutate({ ids: selectedIds, status: "ready" })}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-emerald-200 hover:bg-emerald-500/25"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              Sẵn sàng
            </button>
            <button
              type="button"
              disabled={bulkStatusMutation.isPending}
              onClick={() => bulkStatusMutation.mutate({ ids: selectedIds, status: "used" })}
              className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-sky-200 hover:bg-sky-500/25"
            >
              <Check className="h-3.5 w-3.5" />
              Đánh dấu đã dùng
            </button>
            <button
              type="button"
              disabled={bulkStatusMutation.isPending}
              onClick={() => bulkStatusMutation.mutate({ ids: selectedIds, status: "archived" })}
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-zinc-200 hover:bg-zinc-700"
            >
              <Archive className="h-3.5 w-3.5" />
              Lưu trữ
            </button>
            <button
              type="button"
              onClick={() => {
                setDeletePhysicalFile(false);
                setDeleteDialog({ mode: "bulk_items", ids: selectedIds });
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1.5 text-rose-200 hover:bg-rose-500/25"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Xóa ({selectedIds.length})
            </button>
          </div>
        </div>
      )}

      {/* Main Unified List */}
      {isLoading ? (
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-12 text-center text-sm text-zinc-400">
          Đang tải Kho Content...
        </div>
      ) : unifiedEntries.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-12 text-center">
          <Clapperboard className="h-10 w-10 text-zinc-600" />
          <h3 className="mt-3 text-base font-semibold text-zinc-200">
            Chưa có mục Content nào phù hợp
          </h3>
          <p className="mt-1 max-w-md text-xs text-zinc-400">
            Video được render từ <strong>Batch Preset</strong> và <strong>Auto Reels</strong> (cả Kiểu 1 và Kiểu 2 chờ gắn video) đều tập trung tại đây.
          </p>
          <button
            type="button"
            onClick={() => setShowCreateModal(true)}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            Thêm Content đầu tiên
          </button>
        </div>
      ) : viewMode === "grid" ? (
        <div className="grid gap-4 xl:grid-cols-2">
          {unifiedEntries.map((entry) => {
            if (entry.kind === "waiting_source") {
              const src = entry.source;
              const st = SOURCE_STATUS_META[src.status];
              const og = ORIGIN_META[src.origin_mode];
              const isUsed = src.status === "used";

              return (
                <div
                  key={entry.key}
                  className="group flex flex-col overflow-hidden rounded-2xl border border-amber-500/30 bg-zinc-900/60 transition hover:border-amber-500/50 sm:flex-row"
                >
                  {/* Left: Placeholder for "Chưa có video" (Option 2 Kiểu 2) */}
                  <div className="flex w-full shrink-0 flex-col items-center justify-center gap-3 border-b border-zinc-800 bg-zinc-950/90 p-4 text-center sm:w-44 sm:border-b-0 sm:border-r">
                    <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-dashed border-amber-500/50 bg-amber-500/10 text-amber-300">
                      <Video className="h-6 w-6" />
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-amber-300">Chưa có video</div>
                      <div className="mt-0.5 text-[10px] text-zinc-500">
                        Chờ gắn video đã render
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={attachMutation.isPending}
                      onClick={() => void handleQuickPickAttachVideos(src)}
                      className="inline-flex w-full items-center justify-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1.5 text-[11px] font-semibold text-white transition hover:bg-amber-500 disabled:opacity-50"
                    >
                      <FolderPlus className="h-3.5 w-3.5" />
                      Gắn video
                    </button>
                    {window.desktopApi && (
                      <button
                        type="button"
                        onClick={() => {
                          setAttachingSource(src);
                          setAttachPathsText("");
                          setAttachPresetLabel("");
                        }}
                        className="text-[10px] text-zinc-400 underline-offset-2 hover:text-zinc-200 hover:underline"
                      >
                        Hoặc dán đường dẫn
                      </button>
                    )}
                  </div>

                  {/* Right Details */}
                  <div className="flex min-w-0 flex-1 flex-col justify-between p-4">
                    <div className="space-y-3">
                      <div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${st.badgeClass}`}
                          >
                            <span className={`h-1.5 w-1.5 rounded-full ${st.dotClass}`} />
                            {st.label}
                          </span>
                          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${og.badgeClass}`}>
                            {og.label}
                          </span>
                          {src.total_chapters !== null && (
                            <span className="inline-flex items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 px-2 py-0.5 text-[10px] font-medium text-violet-300">
                              <BookOpen className="h-2.5 w-2.5" />
                              {src.total_chapters} chương
                            </span>
                          )}
                        </div>

                        <div className="mt-2 flex items-start justify-between gap-2">
                          <h3 className="truncate text-sm font-semibold text-white" title={src.title}>
                            {src.title}
                          </h3>
                          <span className="shrink-0 text-[10px] text-zinc-500">
                            {new Date(src.created_at).toLocaleString("vi-VN")}
                          </span>
                        </div>
                      </div>

                      {/* Caption */}
                      <div className="rounded-xl border border-zinc-800/90 bg-zinc-950/70 p-2.5">
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                            Caption
                          </span>
                          <div className="flex items-center gap-1">
                            {src.caption && (
                              <button
                                type="button"
                                onClick={() =>
                                  void handleCopy(src.caption, `scap-${src.id}`, "Caption")
                                }
                                className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-zinc-400 hover:bg-zinc-800 hover:text-white"
                              >
                                {copiedKey === `scap-${src.id}` ? (
                                  <Check className="h-3 w-3 text-emerald-400" />
                                ) : (
                                  <Copy className="h-3 w-3" />
                                )}
                                Copy
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => handleOpenSourceEdit(src)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-indigo-400 hover:bg-indigo-500/15"
                            >
                              <Pencil className="h-2.5 w-2.5" />
                              Sửa
                            </button>
                          </div>
                        </div>
                        {src.caption ? (
                          <p className="line-clamp-3 whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-200">
                            {src.caption}
                          </p>
                        ) : (
                          <p className="text-[11px] italic text-zinc-500">Trống</p>
                        )}
                      </div>

                      {/* Link Chương 1 */}
                      <div className="rounded-xl border border-zinc-800/90 bg-zinc-950/70 p-2.5">
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                            <Link2 className="h-3 w-3 text-sky-400" />
                            Link Chương 1
                          </span>
                          {src.first_chapter_url && (
                            <div className="flex items-center gap-1">
                              <button
                                type="button"
                                onClick={() =>
                                  void openUrlInAppBrowser(
                                    src.first_chapter_url,
                                    `Chương 1 — ${src.title}`,
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-sky-400 hover:bg-sky-500/15"
                              >
                                <ExternalLink className="h-3 w-3" />
                                Mở
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  void handleCopy(
                                    src.first_chapter_url,
                                    `surl-${src.id}`,
                                    "Link Chương 1",
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-zinc-400 hover:bg-zinc-800 hover:text-white"
                              >
                                <Copy className="h-3 w-3" />
                                Copy
                              </button>
                            </div>
                          )}
                        </div>
                        {src.first_chapter_url ? (
                          <button
                            type="button"
                            onClick={() =>
                              void openUrlInAppBrowser(
                                src.first_chapter_url,
                                `Chương 1 — ${src.title}`,
                              )
                            }
                            className="block w-full truncate text-left text-xs text-sky-300 underline decoration-sky-500/40 underline-offset-2 hover:text-sky-200"
                          >
                            {src.first_chapter_url}
                          </button>
                        ) : (
                          <p className="text-[11px] italic text-zinc-500">Trống</p>
                        )}
                      </div>
                    </div>

                    {/* Footer: Xem video gốc + Đánh dấu đã dùng + Edit/Delete */}
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-800/80 pt-2.5 text-[11px]">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          disabled={!src.sample_video_exists}
                          onClick={() => openOriginalVideoForSource(src)}
                          title={
                            src.sample_video_exists
                              ? `Xem video gốc (${src.sample_video_filename})`
                              : "Không có file video gốc trên máy"
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
                        >
                          <Play className="h-3 w-3 fill-current" />
                          Xem video gốc
                        </button>

                        {src.source_reels_url && (
                          <button
                            type="button"
                            onClick={() =>
                              void openUrlInAppBrowser(
                                src.source_reels_url!,
                                `Reels gốc — ${src.title}`,
                              )
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-zinc-300 hover:bg-zinc-800"
                            title="Mở link Reels gốc trong trình duyệt nội bộ"
                          >
                            <ExternalLink className="h-3 w-3" />
                            Reels
                          </button>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          disabled={quickSourceStatusMutation.isPending}
                          onClick={() =>
                            quickSourceStatusMutation.mutate({
                              id: src.id,
                              status: isUsed ? "waiting_video" : "used",
                            })
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 font-medium transition ${
                            isUsed
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                              : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                          }`}
                        >
                          {isUsed ? (
                            <>
                              <RotateCcw className="h-3 w-3" />
                              Chuyển chờ video
                            </>
                          ) : (
                            <>
                              <Check className="h-3 w-3" />
                              Đánh dấu đã dùng
                            </>
                          )}
                        </button>

                        <button
                          type="button"
                          onClick={() => handleOpenSourceEdit(src)}
                          className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-zinc-200 hover:bg-zinc-800"
                        >
                          <Pencil className="h-3 w-3" />
                          Sửa
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setDeletePhysicalFile(false);
                            setDeleteDialog({
                              mode: "single_source",
                              source: src,
                              ids: [src.id],
                            });
                          }}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-500/35 bg-rose-500/10 px-2 py-1 text-rose-300 hover:bg-rose-500/20"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              );
            }

            // Kind === "item" (Rendered ContentItem)
            const item = entry.item;
            const selected = selectedIds.includes(item.id);
            const st = ITEM_STATUS_META[item.status];
            const og = ORIGIN_META[item.origin_mode];
            const thumbSrc = item.thumbnail_url ? `${backendBaseUrl}${item.thumbnail_url}` : null;
            const isUsed = item.status === "used";

            return (
              <div
                key={entry.key}
                className={`group flex flex-col overflow-hidden rounded-2xl border bg-zinc-900/60 transition sm:flex-row ${
                  selected
                    ? "border-indigo-500 ring-1 ring-indigo-500/60"
                    : "border-zinc-800 hover:border-zinc-700"
                }`}
              >
                {/* Left Rendered Video Thumbnail (hover zoom + click preview) */}
                <div className="relative w-full shrink-0 bg-zinc-950 sm:w-44">
                  <label
                    onClick={(e) => e.stopPropagation()}
                    className="absolute left-2 top-2 z-20 flex h-6 w-6 cursor-pointer items-center justify-center rounded-md bg-black/65 backdrop-blur-xs hover:bg-black/85"
                  >
                    <input
                      type="checkbox"
                      checked={selected}
                      onChange={() => toggleSelect(item.id)}
                      className="h-3.5 w-3.5 rounded border-zinc-500 bg-zinc-900 text-indigo-600"
                    />
                  </label>

                  <button
                    type="button"
                    onClick={() => openRenderedVideoPreview(item)}
                    className="group/thumb relative block aspect-[9/14] h-full w-full overflow-hidden bg-zinc-950 text-left focus:outline-none"
                  >
                    {thumbSrc && item.video_exists ? (
                      <img
                        src={thumbSrc}
                        alt={item.title}
                        loading="lazy"
                        className="h-full w-full object-cover transition-transform duration-300 ease-out group-hover/thumb:scale-110"
                      />
                    ) : (
                      <div className="flex h-full min-h-[190px] w-full flex-col items-center justify-center gap-1.5 p-3 text-center text-zinc-500">
                        {item.video_exists ? (
                          <Film className="h-8 w-8 text-zinc-600" />
                        ) : (
                          <>
                            <AlertTriangle className="h-7 w-7 text-amber-500/80" />
                            <span className="text-[10px] text-amber-300">Thiếu file video</span>
                          </>
                        )}
                      </div>
                    )}

                    <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/80 via-transparent to-black/20" />
                    {item.video_exists && (
                      <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition-opacity duration-200 group-hover/thumb:opacity-100">
                        <div className="flex h-11 w-11 items-center justify-center rounded-full bg-indigo-600/90 text-white shadow-lg">
                          <Play className="ml-0.5 h-5 w-5 fill-current" />
                        </div>
                      </div>
                    )}

                    {item.video_width && item.video_height && (
                      <span className="pointer-events-none absolute right-2 top-2 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-zinc-200">
                        {item.video_width}×{item.video_height}
                      </span>
                    )}

                    <div className="pointer-events-none absolute inset-x-2 bottom-2 flex items-center justify-between text-[10px] font-medium text-zinc-200">
                      <span className="rounded bg-black/75 px-1.5 py-0.5">
                        {formatDuration(item.video_duration_seconds)}
                      </span>
                      <span className="rounded bg-black/75 px-1.5 py-0.5">
                        {formatFileSize(item.video_size_bytes)}
                      </span>
                    </div>
                  </button>
                </div>

                {/* Right Content Details */}
                <div className="flex min-w-0 flex-1 flex-col justify-between p-4">
                  <div className="space-y-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${st.badgeClass}`}
                        >
                          <span className={`h-1.5 w-1.5 rounded-full ${st.dotClass}`} />
                          {st.label}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${og.badgeClass}`}
                        >
                          {og.label}
                        </span>
                        {item.preset_name && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/35 bg-indigo-500/10 px-2 py-0.5 text-[10px] font-medium text-indigo-300">
                            <Sparkles className="h-2.5 w-2.5" />
                            {item.preset_name}
                          </span>
                        )}
                        {item.total_chapters !== null && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 px-2 py-0.5 text-[10px] font-medium text-violet-300">
                            <BookOpen className="h-2.5 w-2.5" />
                            {item.total_chapters} chương
                          </span>
                        )}
                        {item.owner_page_name && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-sky-500/35 bg-sky-500/15 px-2 py-0.5 text-[10px] font-medium text-sky-300">
                            Page: {item.owner_page_name} ({item.posted_count}x)
                          </span>
                        )}
                      </div>

                      <div className="mt-2 flex items-start justify-between gap-2">
                        <h3
                          className="truncate font-mono text-sm font-semibold text-white"
                          title={item.title}
                        >
                          {item.title}
                        </h3>
                        <span className="shrink-0 text-[10px] text-zinc-500">
                          {new Date(item.created_at).toLocaleString("vi-VN")}
                        </span>
                      </div>
                    </div>

                    {/* Caption Box */}
                    <div className="rounded-xl border border-zinc-800/90 bg-zinc-950/70 p-2.5">
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                          Caption
                        </span>
                        <div className="flex items-center gap-1">
                          {item.caption && (
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopy(item.caption, `cap-${item.id}`, "Caption")
                              }
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            >
                              {copiedKey === `cap-${item.id}` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                              Copy
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setEditingItem(item)}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-indigo-400 hover:bg-indigo-500/15"
                          >
                            <Pencil className="h-2.5 w-2.5" />
                            Sửa
                          </button>
                        </div>
                      </div>
                      {item.caption ? (
                        <p className="line-clamp-3 whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-200">
                          {item.caption}
                        </p>
                      ) : (
                        <p className="text-[11px] italic text-zinc-500">
                          Trống (bấm Sửa để thêm caption)
                        </p>
                      )}
                    </div>

                    {/* First Chapter URL Box */}
                    <div className="rounded-xl border border-zinc-800/90 bg-zinc-950/70 p-2.5">
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                          <Link2 className="h-3 w-3 text-sky-400" />
                          Link Chương 1
                        </span>
                        {item.first_chapter_url && (
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() =>
                                void openUrlInAppBrowser(
                                  item.first_chapter_url,
                                  `Chương 1 — ${item.title}`,
                                )
                              }
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-sky-400 hover:bg-sky-500/15"
                            >
                              <ExternalLink className="h-3 w-3" />
                              Mở
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopy(
                                  item.first_chapter_url,
                                  `url-${item.id}`,
                                  "Link Chương 1",
                                )
                              }
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            >
                              {copiedKey === `url-${item.id}` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                              Copy
                            </button>
                          </div>
                        )}
                      </div>
                      {item.first_chapter_url ? (
                        <button
                          type="button"
                          onClick={() =>
                            void openUrlInAppBrowser(
                              item.first_chapter_url,
                              `Chương 1 — ${item.title}`,
                            )
                          }
                          title={item.first_chapter_url}
                          className="block w-full truncate text-left text-xs text-sky-300 underline decoration-sky-500/40 underline-offset-2 hover:text-sky-200"
                        >
                          {item.first_chapter_url}
                        </button>
                      ) : (
                        <p className="text-[11px] italic text-zinc-500">Trống</p>
                      )}
                    </div>
                  </div>

                  {/* Card Footer: Xem video gốc + Đánh dấu đã dùng + Copy/Explorer/Edit/Delete */}
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-800/80 pt-2.5 text-[11px]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        disabled={!item.original_video_exists}
                        onClick={() => openOriginalVideoForItem(item)}
                        title={
                          item.original_video_exists
                            ? `Xem video gốc (${item.original_video_filename})`
                            : "Mục này chưa có video gốc trên máy"
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
                      >
                        <Play className="h-3 w-3 fill-current" />
                        Xem video gốc
                      </button>

                      {item.source_reels_url && (
                        <button
                          type="button"
                          onClick={() =>
                            void openUrlInAppBrowser(
                              item.source_reels_url!,
                              `Reels gốc — ${item.title}`,
                            )
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-zinc-300 hover:bg-zinc-800"
                          title="Mở link Reels gốc trong trình duyệt nội bộ"
                        >
                          <ExternalLink className="h-3 w-3" />
                          Reels
                        </button>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        disabled={quickItemStatusMutation.isPending}
                        onClick={() =>
                          quickItemStatusMutation.mutate({
                            id: item.id,
                            status: isUsed ? "ready" : "used",
                          })
                        }
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 font-medium transition ${
                          isUsed
                            ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                            : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                        }`}
                      >
                        {isUsed ? (
                          <>
                            <RotateCcw className="h-3 w-3" />
                            Chuyển Sẵn sàng
                          </>
                        ) : (
                          <>
                            <Check className="h-3 w-3" />
                            Đánh dấu đã dùng
                          </>
                        )}
                      </button>

                      {item.video_path && (
                        <button
                          type="button"
                          onClick={() =>
                            void handleCopy(
                              item.video_path,
                              `vpath-${item.id}`,
                              "đường dẫn video",
                            )
                          }
                          title={`Sao chép đường dẫn video: ${item.video_path}`}
                          className="rounded-lg border border-zinc-700 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white"
                        >
                          {copiedKey === `vpath-${item.id}` ? (
                            <Check className="h-3.5 w-3.5 text-emerald-400" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" />
                          )}
                        </button>
                      )}
                      {window.desktopApi && item.video_exists && (
                        <button
                          type="button"
                          onClick={() => void window.desktopApi?.revealInExplorer(item.video_path)}
                          title="Mở vị trí file video trong Explorer"
                          className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                        >
                          <FolderOpen className="h-3.5 w-3.5" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setEditingItem(item)}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-zinc-200 hover:bg-zinc-800"
                      >
                        <Pencil className="h-3 w-3" />
                        Chi tiết
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setDeletePhysicalFile(false);
                          setDeleteDialog({ mode: "single_item", item, ids: [item.id] });
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/35 bg-rose-500/10 px-2 py-1 text-rose-300 hover:bg-rose-500/20"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        /* Unified Table View */
        <div className="overflow-x-auto rounded-2xl border border-zinc-800 bg-zinc-900/50">
          <table className="w-full min-w-[1040px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-zinc-800 bg-zinc-950/70 text-[11px] uppercase tracking-wider text-zinc-500">
                <th className="w-10 px-3 py-3">
                  <input
                    type="checkbox"
                    checked={selectedIds.length === items.length && items.length > 0}
                    onChange={toggleSelectAll}
                    className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-indigo-600"
                  />
                </th>
                <th className="w-28 px-3 py-3">Video Render</th>
                <th className="w-32 px-3 py-3">Video gốc</th>
                <th className="px-3 py-3">Tên / Nguồn</th>
                <th className="w-[24%] px-3 py-3">Caption</th>
                <th className="w-[18%] px-3 py-3">Link Chương 1</th>
                <th className="w-40 px-3 py-3">Chế độ dùng</th>
                <th className="w-36 px-3 py-3 text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/80">
              {unifiedEntries.map((entry) => {
                if (entry.kind === "waiting_source") {
                  const src = entry.source;
                  const og = ORIGIN_META[src.origin_mode];
                  const isUsed = src.status === "used";
                  return (
                    <tr key={entry.key} className="bg-amber-950/10 hover:bg-zinc-900/80">
                      <td className="px-3 py-2.5 align-top text-zinc-600">—</td>
                      <td className="px-3 py-2.5 align-top">
                        <div className="space-y-1.5">
                          <div className="rounded border border-dashed border-amber-500/40 bg-amber-500/10 px-2 py-1 text-center text-[10px] font-medium text-amber-300">
                            Chưa có video
                          </div>
                          <button
                            type="button"
                            onClick={() => void handleQuickPickAttachVideos(src)}
                            className="inline-flex w-full items-center justify-center gap-1 rounded bg-amber-600 px-2 py-1 text-[10px] font-semibold text-white hover:bg-amber-500"
                          >
                            <FolderPlus className="h-3 w-3" />
                            Gắn video
                          </button>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <button
                          type="button"
                          disabled={!src.sample_video_exists}
                          onClick={() => openOriginalVideoForSource(src)}
                          className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
                        >
                          <Play className="h-3 w-3 fill-current" />
                          Xem gốc
                        </button>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <div className="font-medium text-white">{src.title}</div>
                        <div className="mt-1 flex flex-wrap items-center gap-1">
                          <span className={`rounded-full border px-1.5 py-0.5 text-[10px] ${og.badgeClass}`}>
                            {og.label}
                          </span>
                          {src.total_chapters !== null && (
                            <span className="rounded-full border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] text-violet-300">
                              {src.total_chapters} ch
                            </span>
                          )}
                        </div>
                        <div className="mt-1 text-[10px] text-zinc-500">
                          {new Date(src.created_at).toLocaleDateString("vi-VN")}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        {src.caption ? (
                          <p className="line-clamp-2 whitespace-pre-wrap break-words text-zinc-300">
                            {src.caption}
                          </p>
                        ) : (
                          <span className="italic text-zinc-600">Trống</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        {src.first_chapter_url ? (
                          <button
                            type="button"
                            onClick={() =>
                              void openUrlInAppBrowser(
                                src.first_chapter_url,
                                `Chương 1 — ${src.title}`,
                              )
                            }
                            className="block max-w-[180px] truncate text-left text-sky-300 underline decoration-sky-500/40 hover:text-sky-200"
                          >
                            {src.first_chapter_url}
                          </button>
                        ) : (
                          <span className="italic text-zinc-600">Trống</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <button
                          type="button"
                          disabled={quickSourceStatusMutation.isPending}
                          onClick={() =>
                            quickSourceStatusMutation.mutate({
                              id: src.id,
                              status: isUsed ? "waiting_video" : "used",
                            })
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium ${
                            isUsed
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                              : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                          }`}
                        >
                          {isUsed ? (
                            <>
                              <RotateCcw className="h-3 w-3" />
                              Chờ video
                            </>
                          ) : (
                            <>
                              <Check className="h-3 w-3" />
                              Đánh dấu đã dùng
                            </>
                          )}
                        </button>
                      </td>
                      <td className="px-3 py-2.5 text-right align-top">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => handleOpenSourceEdit(src)}
                            title="Sửa"
                            className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDeletePhysicalFile(false);
                              setDeleteDialog({
                                mode: "single_source",
                                source: src,
                                ids: [src.id],
                              });
                            }}
                            title="Xóa"
                            className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                }

                const item = entry.item;
                const selected = selectedIds.includes(item.id);
                const og = ORIGIN_META[item.origin_mode];
                const thumbSrc = item.thumbnail_url
                  ? `${backendBaseUrl}${item.thumbnail_url}`
                  : null;
                const isUsed = item.status === "used";

                return (
                  <tr
                    key={entry.key}
                    className={`transition ${
                      selected ? "bg-indigo-500/10" : "hover:bg-zinc-900/80"
                    }`}
                  >
                    <td className="px-3 py-2.5 align-top">
                      <input
                        type="checkbox"
                        checked={selected}
                        onChange={() => toggleSelect(item.id)}
                        className="mt-1 h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-indigo-600"
                      />
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <button
                        type="button"
                        onClick={() => openRenderedVideoPreview(item)}
                        className="group/t relative block h-16 w-11 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950"
                      >
                        {thumbSrc && item.video_exists ? (
                          <img
                            src={thumbSrc}
                            alt={item.title}
                            loading="lazy"
                            className="h-full w-full object-cover transition-transform duration-200 group-hover/t:scale-110"
                          />
                        ) : (
                          <div className="flex h-full w-full items-center justify-center text-zinc-600">
                            <Film className="h-4 w-4" />
                          </div>
                        )}
                        <div className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 transition group-hover/t:opacity-100">
                          <Play className="h-4 w-4 fill-white text-white" />
                        </div>
                      </button>
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <button
                        type="button"
                        disabled={!item.original_video_exists}
                        onClick={() => openOriginalVideoForItem(item)}
                        className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
                      >
                        <Play className="h-3 w-3 fill-current" />
                        Xem gốc
                      </button>
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <div className="font-mono font-medium text-white">{item.title}</div>
                      <div className="mt-1 flex flex-wrap items-center gap-1">
                        <span
                          className={`rounded-full border px-1.5 py-0.5 text-[10px] ${og.badgeClass}`}
                        >
                          {og.label}
                        </span>
                        {item.preset_name && (
                          <span className="rounded-full border border-indigo-500/35 bg-indigo-500/10 px-1.5 py-0.5 text-[10px] text-indigo-300">
                            {item.preset_name}
                          </span>
                        )}
                        {item.total_chapters !== null && (
                          <span className="rounded-full border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] text-violet-300">
                            {item.total_chapters} ch
                          </span>
                        )}
                      </div>
                      <div className="mt-1 text-[10px] text-zinc-500">
                        {formatDuration(item.video_duration_seconds)} ·{" "}
                        {formatFileSize(item.video_size_bytes)} ·{" "}
                        {new Date(item.created_at).toLocaleDateString("vi-VN")}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      {item.caption ? (
                        <div className="space-y-1">
                          <p className="line-clamp-2 whitespace-pre-wrap break-words text-zinc-300">
                            {item.caption}
                          </p>
                          <button
                            type="button"
                            onClick={() =>
                              void handleCopy(item.caption, `tcap-${item.id}`, "Caption")
                            }
                            className="inline-flex items-center gap-1 text-[10px] text-zinc-400 hover:text-white"
                          >
                            <Copy className="h-2.5 w-2.5" />
                            Copy caption
                          </button>
                        </div>
                      ) : (
                        <span className="italic text-zinc-600">Trống</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      {item.first_chapter_url ? (
                        <div className="space-y-1">
                          <button
                            type="button"
                            onClick={() =>
                              void openUrlInAppBrowser(
                                item.first_chapter_url,
                                `Chương 1 — ${item.title}`,
                              )
                            }
                            className="block max-w-[180px] truncate text-left text-sky-300 underline decoration-sky-500/40 hover:text-sky-200"
                            title={item.first_chapter_url}
                          >
                            {item.first_chapter_url}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void handleCopy(
                                item.first_chapter_url,
                                `turl-${item.id}`,
                                "Link Chương 1",
                              )
                            }
                            className="inline-flex items-center gap-1 text-[10px] text-zinc-400 hover:text-white"
                          >
                            <Copy className="h-2.5 w-2.5" />
                            Copy link
                          </button>
                        </div>
                      ) : (
                        <span className="italic text-zinc-600">Trống</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <div className="flex flex-col items-start gap-1.5">
                        <button
                          type="button"
                          disabled={quickItemStatusMutation.isPending}
                          onClick={() =>
                            quickItemStatusMutation.mutate({
                              id: item.id,
                              status: isUsed ? "ready" : "used",
                            })
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium ${
                            isUsed
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                              : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                          }`}
                        >
                          {isUsed ? (
                            <>
                              <RotateCcw className="h-3 w-3" />
                              Chuyển Sẵn sàng
                            </>
                          ) : (
                            <>
                              <Check className="h-3 w-3" />
                              Đánh dấu đã dùng
                            </>
                          )}
                        </button>
                        <select
                          value={item.status}
                          onChange={(e) =>
                            quickItemStatusMutation.mutate({
                              id: item.id,
                              status: e.target.value as ContentStatus,
                            })
                          }
                          className="rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-0.5 text-[10px] text-zinc-300 focus:border-indigo-500 focus:outline-none"
                        >
                          <option value="ready">Sẵn sàng</option>
                          <option value="used">Đã dùng</option>
                          <option value="archived">Lưu trữ</option>
                        </select>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right align-top">
                      <div className="inline-flex items-center gap-1">
                        {item.video_path && (
                          <button
                            type="button"
                            onClick={() =>
                              void handleCopy(
                                item.video_path,
                                `tvpath-${item.id}`,
                                "đường dẫn video",
                              )
                            }
                            title={`Sao chép đường dẫn video: ${item.video_path}`}
                            className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white"
                          >
                            {copiedKey === `tvpath-${item.id}` ? (
                              <Check className="h-3.5 w-3.5 text-emerald-400" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" />
                            )}
                          </button>
                        )}
                        {window.desktopApi && item.video_exists && (
                          <button
                            type="button"
                            onClick={() => void window.desktopApi?.revealInExplorer(item.video_path)}
                            title="Mở vị trí file video trong Explorer"
                            className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                          >
                            <FolderOpen className="h-3.5 w-3.5" />
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setEditingItem(item)}
                          title="Chỉnh sửa"
                          className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setDeletePhysicalFile(false);
                            setDeleteDialog({ mode: "single_item", item, ids: [item.id] });
                          }}
                          title="Xóa"
                          className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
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

      {/* Create Content Modal */}
      {showCreateModal && (
        <ContentCreateModal
          backendBaseUrl={backendBaseUrl}
          onClose={() => setShowCreateModal(false)}
          onCreated={(created) => {
            setShowCreateModal(false);
            setBanner({ tone: "ok", text: `Đã lưu '${created.title}' vào Kho Content.` });
            invalidate();
          }}
        />
      )}

      {/* Edit ContentItem Modal */}
      {editingItem && (
        <ContentEditModal
          item={editingItem}
          onClose={() => setEditingItem(null)}
          onSaved={(updated) => {
            setEditingItem(null);
            setBanner({ tone: "ok", text: `Đã cập nhật Content '${updated.title}'.` });
            invalidate();
          }}
        />
      )}

      {/* Edit Waiting Source Modal */}
      {editingSource && (
        <div
          onClick={() => setEditingSource(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <h3 className="text-base font-semibold text-white">
                Sửa nội dung chờ gắn video
              </h3>
              <button
                type="button"
                onClick={() => setEditingSource(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-3 text-xs">
              <label className="block space-y-1">
                <span className="text-zinc-300">Tiêu đề</span>
                <input
                  type="text"
                  value={sourceTitleDraft}
                  onChange={(e) => setSourceTitleDraft(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-zinc-300">Caption</span>
                <textarea
                  rows={4}
                  value={sourceCaptionDraft}
                  onChange={(e) => setSourceCaptionDraft(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-zinc-300">Link Chương 1</span>
                <input
                  type="text"
                  value={sourceLinkDraft}
                  onChange={(e) => setSourceLinkDraft(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-zinc-300">Đường dẫn video gốc (tùy chọn)</span>
                <input
                  type="text"
                  value={sourceSampleDraft}
                  onChange={(e) => setSourceSampleDraft(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditingSource(null)}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Huỷ
              </button>
              <button
                type="button"
                disabled={saveSourceMutation.isPending}
                onClick={() => saveSourceMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {saveSourceMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                Lưu thay đổi
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Attach Videos Modal (paste paths fallback / optional preset label) */}
      {attachingSource && (
        <div
          onClick={() => setAttachingSource(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <h3 className="text-base font-semibold text-white">
                Gắn video cho &ldquo;{attachingSource.title}&rdquo;
              </h3>
              <button
                type="button"
                onClick={() => setAttachingSource(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-3 text-xs">
              {window.desktopApi && (
                <button
                  type="button"
                  onClick={async () => {
                    const picked = await window.desktopApi?.selectVideoFiles();
                    if (picked && picked.length > 0) {
                      attachMutation.mutate({
                        sourceId: attachingSource.id,
                        paths: picked,
                        presetName: attachPresetLabel.trim() || undefined,
                      });
                    }
                  }}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-indigo-500/40 bg-indigo-500/15 py-2.5 font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <FolderPlus className="h-4 w-4" />
                  Chọn file video từ máy tính
                </button>
              )}

              <label className="block space-y-1">
                <span className="text-zinc-300">Hoặc dán đường dẫn file video (mỗi dòng 1 file)</span>
                <textarea
                  rows={4}
                  value={attachPathsText}
                  onChange={(e) => setAttachPathsText(e.target.value)}
                  placeholder="C:\Videos\20261205_482917.mp4"
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-zinc-300">Nhãn Preset / Ghi chú (tùy chọn)</span>
                <input
                  type="text"
                  value={attachPresetLabel}
                  onChange={(e) => setAttachPresetLabel(e.target.value)}
                  placeholder="VD: CapCut Ngoài"
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setAttachingSource(null)}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Huỷ
              </button>
              <button
                type="button"
                disabled={attachMutation.isPending}
                onClick={() => {
                  const lines = attachPathsText
                    .split(/\r?\n/)
                    .map((s) => s.trim())
                    .filter(Boolean);
                  if (lines.length === 0) return;
                  attachMutation.mutate({
                    sourceId: attachingSource.id,
                    paths: lines,
                    presetName: attachPresetLabel.trim() || undefined,
                  });
                }}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-2 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
              >
                {attachMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FolderPlus className="h-3.5 w-3.5" />
                )}
                Xác nhận gắn video
              </button>
            </div>
          </div>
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

      {/* Delete Confirmation Dialog */}
      {deleteDialog && (
        <div
          onClick={() => setDeleteDialog(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
          >
            <h3 className="text-base font-semibold text-white">
              {deleteDialog.mode === "single_item"
                ? `Xóa Content '${deleteDialog.item?.title}'?`
                : deleteDialog.mode === "single_source"
                  ? `Xóa gói chờ video '${deleteDialog.source?.title}'?`
                  : `Xóa ${deleteDialog.ids.length} mục Content đã chọn?`}
            </h3>
            <p className="mt-1.5 text-xs text-zinc-400">
              Mặc định chỉ xóa bản ghi trong Kho Content và giữ nguyên file video trên ổ đĩa.
            </p>

            <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              <input
                type="checkbox"
                checked={deletePhysicalFile}
                onChange={(e) => setDeletePhysicalFile(e.target.checked)}
                className="mt-0.5 h-3.5 w-3.5 rounded border-rose-400 bg-zinc-950 text-rose-600"
              />
              <span>
                <strong>Xóa luôn file video trên ổ cứng</strong> (chỉ xóa khi không còn mục Content nào khác dùng chung file).
              </span>
            </label>

            <div className="mt-5 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeleteDialog(null)}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
              >
                Huỷ
              </button>
              <button
                type="button"
                disabled={confirmDeleteMutation.isPending}
                onClick={() => confirmDeleteMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-60"
              >
                <Trash2 className="h-3.5 w-3.5" />
                {confirmDeleteMutation.isPending ? "Đang xóa..." : "Xác nhận xóa"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function SummaryCard({
  label,
  count,
  sub,
  active,
  accent,
  onClick,
}: {
  label: string;
  count: number;
  sub: string;
  active: boolean;
  accent: "indigo" | "emerald" | "amber" | "sky" | "zinc";
  onClick: () => void;
}) {
  const accentRing: Record<typeof accent, string> = {
    indigo: active
      ? "border-indigo-500/70 bg-indigo-500/10"
      : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700",
    emerald: active
      ? "border-emerald-500/70 bg-emerald-500/10"
      : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700",
    amber: active
      ? "border-amber-500/70 bg-amber-500/10"
      : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700",
    sky: active
      ? "border-sky-500/70 bg-sky-500/10"
      : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700",
    zinc: active
      ? "border-zinc-500/70 bg-zinc-800/70"
      : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700",
  };

  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-xl border p-3.5 text-left transition ${accentRing[accent]}`}
    >
      <div className="text-xs font-medium text-zinc-400">{label}</div>
      <div className="mt-1 text-2xl font-semibold tracking-tight text-white">{count}</div>
      <div className="mt-0.5 truncate text-[11px] text-zinc-500">{sub}</div>
    </button>
  );
}
