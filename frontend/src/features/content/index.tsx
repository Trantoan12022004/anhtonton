import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clapperboard, Plus } from "lucide-react";
import { getBackendBaseUrl } from "../../shared/api/client";
import { VideoPreviewModal, type VideoFileItem } from "../../shared/components/media";
import { fetchSystemSettings } from "../system/api";
import { StorageLocationModal } from "../system/components/StorageLocationModal";
import {
  attachVideosToSource,
  bulkAssignContentProject,
  bulkDeleteContentMixed,
  bulkUpdateContentStatus,
  createContentProject,
  deleteContentItem,
  deleteContentProject,
  deleteContentSource,
  downloadContentExcel,
  exportContentBundle,
  fetchContentProjects,
  fetchUnifiedContent,
  moveContentOrder,
  updateContentItem,
  updateContentProject,
  updateContentSource,
} from "./api";
import { ContentBulkBar } from "./components/ContentBulkBar";
import { ContentBundleExportModal } from "./components/ContentBundleExportModal";
import { ContentCard, type ContentEntryActions } from "./components/ContentCard";
import { ContentCreateModal } from "./components/ContentCreateModal";
import { ContentDeleteModal, type ContentDeleteDialogState } from "./components/ContentDeleteModal";
import { ContentEditModal } from "./components/ContentEditModal";
import { ContentPagination } from "./components/ContentPagination";
import {
  ContentProjectDeleteModal,
  ContentProjectEditModal,
} from "./components/ContentProjectModals";
import {
  ContentAttachVideosModal,
  ContentSourceEditModal,
} from "./components/ContentSourceModals";
import { ContentTableView } from "./components/ContentTableView";
import { ContentToolbar } from "./components/ContentToolbar";
import {
  ITEM_STATUS_META,
  PROJECT_COLOR_PALETTE,
  SOURCE_STATUS_META,
} from "./constants";
import {
  contentItemOriginalToVideoFile,
  contentItemToVideoFile,
  contentSourceSampleToVideoFile,
  type ContentItem,
  type ContentOriginMode,
  type ContentProject,
  type ContentSortBy,
  type ContentSource,
  type ContentSourceStatus,
  type ContentStatus,
  type UnifiedContentStatusFilter,
} from "./types";

const PAGE_SIZE_STORAGE_KEY = "anhtonton_content_page_size";
const VIEW_MODE_STORAGE_KEY = "anhtonton_content_view_mode";

function readInitialPageSize(): number {
  try {
    const raw = Number(localStorage.getItem(PAGE_SIZE_STORAGE_KEY));
    if (raw === 24 || raw === 48 || raw === 100) return raw;
  } catch {
    // ignore storage errors
  }
  return 48;
}

function readInitialViewMode(): "grid" | "table" {
  try {
    const raw = localStorage.getItem(VIEW_MODE_STORAGE_KEY);
    if (raw === "grid" || raw === "table") return raw;
  } catch {
    // ignore storage errors
  }
  return "grid";
}

export function ContentWarehouseModule() {
  const queryClient = useQueryClient();
  const topAnchorRef = useRef<HTMLDivElement | null>(null);
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8766");

  // Filters & Pagination
  const [statusFilter, setStatusFilter] = useState<UnifiedContentStatusFilter>("all");
  const [originFilter, setOriginFilter] = useState<ContentOriginMode | "all">("all");
  const [presetFilter, setPresetFilter] = useState<string>("all");
  const [batchFilter, setBatchFilter] = useState<string>("all");
  const [projectFilter, setProjectFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<ContentSortBy>("order_asc");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(readInitialPageSize);
  const [viewMode, setViewMode] = useState<"grid" | "table">(readInitialViewMode);

  // Debounce search input (250ms)
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  // Reset to page 1 when filters/search change
  useEffect(() => {
    setPage(1);
  }, [statusFilter, originFilter, presetFilter, batchFilter, projectFilter, sortBy, debouncedSearch]);

  // Persist view preferences
  const handlePageSizeChange = (nextSize: number) => {
    setPageSize(nextSize);
    setPage(1);
    try {
      localStorage.setItem(PAGE_SIZE_STORAGE_KEY, String(nextSize));
    } catch {
      // ignore
    }
  };

  const handleViewModeChange = (nextMode: "grid" | "table") => {
    setViewMode(nextMode);
    try {
      localStorage.setItem(VIEW_MODE_STORAGE_KEY, nextMode);
    } catch {
      // ignore
    }
  };

  // Selection state (supports multi-page selection keys: "item-<id>" | "source-<id>")
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [lastClickedKey, setLastClickedKey] = useState<string | null>(null);
  const [bulkProjectTarget, setBulkProjectTarget] = useState<string>("");

  // Modals & transient UI state
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showStorageModal, setShowStorageModal] = useState(false);
  const [editingItem, setEditingItem] = useState<ContentItem | null>(null);

  const [editingSource, setEditingSource] = useState<ContentSource | null>(null);
  const [sourceTitleDraft, setSourceTitleDraft] = useState("");
  const [sourceCaptionDraft, setSourceCaptionDraft] = useState("");
  const [sourceLinkDraft, setSourceLinkDraft] = useState("");
  const [sourceSampleDraft, setSourceSampleDraft] = useState("");
  const [sourceProjectDraft, setSourceProjectDraft] = useState<string>("");

  const [projectModal, setProjectModal] = useState<{
    mode: "create" | "edit";
    project?: ContentProject;
  } | null>(null);
  const [projNameDraft, setProjNameDraft] = useState("");
  const [projDescDraft, setProjDescDraft] = useState("");
  const [projColorDraft, setProjColorDraft] = useState(PROJECT_COLOR_PALETTE[0]);

  const [deleteProjectDialog, setDeleteProjectDialog] = useState<ContentProject | null>(null);
  const [deleteProjectContents, setDeleteProjectContents] = useState(false);
  const [deleteProjectFiles, setDeleteProjectFiles] = useState(false);

  const [bundleModal, setBundleModal] = useState<{ scope: "selected" | "filtered" } | null>(null);
  const [bundleTargetDir, setBundleTargetDir] = useState("");
  const [bundlePrefixSeq, setBundlePrefixSeq] = useState(true);
  const [bundleExcelName, setBundleExcelName] = useState("");
  const [exportingExcel, setExportingExcel] = useState(false);

  const [attachingSource, setAttachingSource] = useState<ContentSource | null>(null);
  const [attachPathsText, setAttachPathsText] = useState("");
  const [attachPresetLabel, setAttachPresetLabel] = useState("");

  // Default cleanAll = true ("Xóa sạch toàn bộ" ticked by default)
  const [deleteDialog, setDeleteDialog] = useState<ContentDeleteDialogState | null>(null);
  const [deleteCleanAll, setDeleteCleanAll] = useState(true);

  const [previewState, setPreviewState] = useState<{
    videos: VideoFileItem[];
    index: number;
  } | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);
  }, []);

  // Queries
  const systemSettingsQuery = useQuery({
    queryKey: ["system-settings"],
    queryFn: fetchSystemSettings,
    staleTime: 30_000,
  });
  const storageInfo = systemSettingsQuery.data?.storage;

  const projectsQuery = useQuery({
    queryKey: ["content-projects"],
    queryFn: fetchContentProjects,
    staleTime: 15_000,
  });
  const projects = projectsQuery.data ?? [];

  const unifiedQuery = useQuery({
    queryKey: [
      "content-unified",
      statusFilter,
      originFilter,
      presetFilter,
      batchFilter,
      projectFilter,
      sortBy,
      debouncedSearch,
      page,
      pageSize,
    ],
    queryFn: () =>
      fetchUnifiedContent({
        status: statusFilter,
        origin_mode: originFilter,
        preset_name: presetFilter,
        batch_id: batchFilter,
        project_id: projectFilter,
        sort_by: sortBy,
        search: debouncedSearch || undefined,
        page,
        page_size: pageSize,
      }),
    placeholderData: keepPreviousData,
  });

  const unifiedData = unifiedQuery.data;
  const entries = unifiedData?.entries ?? [];
  const totalFiltered = unifiedData?.total_filtered ?? 0;
  const totalPages = unifiedData?.total_pages ?? 1;
  const currentPage = unifiedData?.page ?? page;
  const pageOffset = (currentPage - 1) * pageSize;

  const summary = unifiedData?.summary ?? {
    total: 0,
    ready_count: 0,
    queued_count: 0,
    waiting_count: 0,
    used_count: 0,
    archived_count: 0,
    option1_count: 0,
    option2_count: 0,
    type2_count: 0,
    manual_count: 0,
  };

  // Sync page if server clamped it (e.g. after deleting last page items)
  useEffect(() => {
    if (unifiedData && unifiedData.page !== page) {
      setPage(unifiedData.page);
    }
  }, [unifiedData, page]);

  const selectedKeySet = useMemo(() => new Set(selectedKeys), [selectedKeys]);
  const pageKeys = useMemo(() => entries.map((e) => e.key), [entries]);
  const allPageSelected = useMemo(
    () => pageKeys.length > 0 && pageKeys.every((k) => selectedKeySet.has(k)),
    [pageKeys, selectedKeySet],
  );

  const selectedItemIds = useMemo(
    () =>
      selectedKeys
        .filter((k) => k.startsWith("item-"))
        .map((k) => Number(k.slice(5)))
        .filter((n) => Number.isFinite(n)),
    [selectedKeys],
  );
  const selectedSourceIds = useMemo(
    () =>
      selectedKeys
        .filter((k) => k.startsWith("source-"))
        .map((k) => Number(k.slice(7)))
        .filter((n) => Number.isFinite(n)),
    [selectedKeys],
  );

  const hasActiveFilters =
    statusFilter !== "all" ||
    originFilter !== "all" ||
    presetFilter !== "all" ||
    batchFilter !== "all" ||
    projectFilter !== "all" ||
    searchInput.trim().length > 0;

  const invalidate = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["content-unified"] });
    void queryClient.invalidateQueries({ queryKey: ["content-items"] });
    void queryClient.invalidateQueries({ queryKey: ["content-sources"] });
    void queryClient.invalidateQueries({ queryKey: ["content-projects"] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-unassigned-content"] });
  }, [queryClient]);

  // Mutations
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
        project_id: sourceProjectDraft ? Number(sourceProjectDraft) : null,
        clear_project: !sourceProjectDraft,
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

  const saveProjectMutation = useMutation({
    mutationFn: async () => {
      const name = projNameDraft.trim();
      if (!name) throw new Error("Tên dự án không được để trống.");
      if (projectModal?.mode === "edit" && projectModal.project) {
        return updateContentProject(projectModal.project.id, {
          name,
          description: projDescDraft.trim() || null,
          color: projColorDraft,
        });
      }
      return createContentProject({
        name,
        description: projDescDraft.trim() || null,
        color: projColorDraft,
      });
    },
    onSuccess: (saved) => {
      setProjectModal(null);
      invalidate();
      setBanner({ tone: "ok", text: `Đã lưu Dự án '${saved.name}'.` });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteProjectMutation = useMutation({
    mutationFn: () => {
      if (!deleteProjectDialog) throw new Error("Chưa chọn dự án.");
      return deleteContentProject(deleteProjectDialog.id, {
        deleteContents: deleteProjectContents,
        deleteVideoFiles: deleteProjectContents && deleteProjectFiles,
      });
    },
    onSuccess: (res) => {
      if (deleteProjectDialog && projectFilter === String(deleteProjectDialog.id)) {
        setProjectFilter("all");
      }
      const fileNote =
        res.deleted_files_count > 0 ? ` và xóa ${res.deleted_files_count} file video` : "";
      setBanner({
        tone: "ok",
        text: deleteProjectContents
          ? `Đã xóa Dự án '${deleteProjectDialog?.name}' kèm toàn bộ Content${fileNote}.`
          : `Đã xóa Dự án '${deleteProjectDialog?.name}' (Content bên trong chuyển về Chưa phân loại).`,
      });
      setDeleteProjectDialog(null);
      setDeleteProjectContents(false);
      setDeleteProjectFiles(false);
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const bulkAssignProjectMutation = useMutation({
    mutationFn: (targetProjectId: number | null) =>
      bulkAssignContentProject({
        item_ids: selectedItemIds,
        source_ids: selectedSourceIds,
        project_id: targetProjectId,
      }),
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: `Đã cập nhật Dự án cho ${res.affected_count} mục Content.` });
      setSelectedKeys([]);
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const moveOrderMutation = useMutation({
    mutationFn: moveContentOrder,
    onSuccess: () => invalidate(),
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const exportBundleMutation = useMutation({
    mutationFn: async () => {
      if (!bundleModal) throw new Error("Thiếu thông tin xuất trọn gói.");
      if (!bundleTargetDir.trim()) throw new Error("Vui lòng chọn thư mục đích.");
      const basePayload =
        bundleModal.scope === "selected"
          ? {
              item_ids: selectedItemIds,
              source_ids: selectedSourceIds,
              sort_by: sortBy,
            }
          : {
              status: statusFilter,
              origin_mode: originFilter,
              preset_name: presetFilter,
              batch_id: batchFilter,
              project_id: projectFilter,
              search: debouncedSearch,
              sort_by: sortBy,
              include_waiting_sources: true,
            };
      return exportContentBundle({
        ...basePayload,
        target_dir: bundleTargetDir.trim(),
        prefix_sequence: bundlePrefixSeq,
        excel_filename: bundleExcelName.trim() || null,
      });
    },
    onSuccess: (res) => {
      setBundleModal(null);
      setBanner({ tone: "ok", text: res.message });
      if (window.desktopApi?.openLocalFolder) {
        void window.desktopApi.openLocalFolder(res.target_dir);
      }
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
      setSelectedKeys([]);
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const confirmDeleteMutation = useMutation({
    mutationFn: async () => {
      if (!deleteDialog) return null;
      if (deleteDialog.mode === "single_item" && deleteDialog.item) {
        return deleteContentItem(deleteDialog.item.id, {
          deleteVideoFile: deleteCleanAll,
          deleteOriginalFile: deleteCleanAll,
          cleanupEmptySource: deleteCleanAll,
        });
      }
      if (deleteDialog.mode === "single_source" && deleteDialog.source) {
        return deleteContentSource(deleteDialog.source.id, {
          deleteChildren: false,
          deleteSampleFile: deleteCleanAll,
          deleteChildrenFiles: deleteCleanAll,
        });
      }
      return bulkDeleteContentMixed({
        item_ids: deleteDialog.itemIds,
        source_ids: deleteDialog.sourceIds,
        delete_video_files: deleteCleanAll,
        delete_original_files: deleteCleanAll,
        cleanup_empty_sources: deleteCleanAll,
      });
    },
    onSuccess: (res) => {
      if (res) {
        const parts: string[] = [];
        if (res.deleted_files_count > 0) {
          parts.push(`${res.deleted_files_count} file video`);
        }
        if ((res.deleted_thumbs_count ?? 0) > 0) {
          parts.push(`${res.deleted_thumbs_count} thumbnail`);
        }
        if ((res.deleted_sources_count ?? 0) > 0 && deleteDialog?.mode !== "single_source") {
          parts.push(`${res.deleted_sources_count} gói nguồn trống`);
        }
        const detail = parts.length > 0 ? ` (đã dọn sạch: ${parts.join(", ")})` : "";
        setBanner({
          tone: "ok",
          text: `Đã xóa ${res.affected_count} mục Content${detail}.`,
        });
      }
      setDeleteDialog(null);
      setDeleteCleanAll(true);
      setSelectedKeys([]);
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  // Playable videos on current page for preview modal navigation
  const playableVideos = useMemo(() => {
    const list: { itemId: number; video: VideoFileItem }[] = [];
    for (const entry of entries) {
      if (entry.kind === "item" && entry.item) {
        const vf = contentItemToVideoFile(entry.item);
        if (vf) list.push({ itemId: entry.item.id, video: vf });
      }
    }
    return list;
  }, [entries]);

  const handleCopy = useCallback(async (text: string, key: string, label: string) => {
    if (!text) return;
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setBanner({ tone: "ok", text: `Đã copy ${label} vào clipboard.` });
    window.setTimeout(() => setCopiedKey(null), 1500);
  }, []);

  const toggleSelectKey = useCallback(
    (key: string, shiftKey = false) => {
      if (shiftKey && lastClickedKey) {
        const fromIdx = pageKeys.indexOf(lastClickedKey);
        const toIdx = pageKeys.indexOf(key);
        if (fromIdx !== -1 && toIdx !== -1) {
          const start = Math.min(fromIdx, toIdx);
          const end = Math.max(fromIdx, toIdx);
          const rangeKeys = pageKeys.slice(start, end + 1);
          setSelectedKeys((prev) => Array.from(new Set([...prev, ...rangeKeys])));
          setLastClickedKey(key);
          return;
        }
      }
      setSelectedKeys((prev) =>
        prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
      );
      setLastClickedKey(key);
    },
    [lastClickedKey, pageKeys],
  );

  const toggleSelectPage = useCallback(() => {
    if (allPageSelected) {
      const pageSet = new Set(pageKeys);
      setSelectedKeys((prev) => prev.filter((k) => !pageSet.has(k)));
    } else {
      setSelectedKeys((prev) => Array.from(new Set([...prev, ...pageKeys])));
    }
  }, [allPageSelected, pageKeys]);

  const selectUsedOnPage = useCallback(() => {
    const usedKeys = entries
      .filter((e) =>
        e.kind === "item" ? e.item?.status === "used" : e.source?.status === "used",
      )
      .map((e) => e.key);
    if (usedKeys.length === 0) {
      setBanner({ tone: "error", text: "Không có mục Đã dùng nào trên trang hiện tại." });
      return;
    }
    setSelectedKeys((prev) => Array.from(new Set([...prev, ...usedKeys])));
  }, [entries]);

  const entryActions = useMemo<ContentEntryActions>(
    () => ({
      onToggleSelect: toggleSelectKey,
      onPreviewRendered: (item) => {
        const idx = playableVideos.findIndex((p) => p.itemId === item.id);
        if (idx === -1) {
          setBanner({
            tone: "error",
            text: `Không tìm thấy file video tại đường dẫn: ${item.video_path}`,
          });
          return;
        }
        setPreviewState({ videos: playableVideos.map((p) => p.video), index: idx });
      },
      onPreviewOriginalItem: (item) => {
        const orig = contentItemOriginalToVideoFile(item);
        if (!orig) {
          setBanner({ tone: "error", text: "Mục này chưa có file video gốc trên máy." });
          return;
        }
        setPreviewState({ videos: [orig], index: 0 });
      },
      onPreviewOriginalSource: (src) => {
        const sample = contentSourceSampleToVideoFile(src);
        if (!sample) {
          setBanner({ tone: "error", text: "Mục này chưa có file video gốc trên máy." });
          return;
        }
        setPreviewState({ videos: [sample], index: 0 });
      },
      onQuickPickAttach: async (src) => {
        if (window.desktopApi?.selectVideoFiles) {
          const picked = await window.desktopApi.selectVideoFiles();
          if (picked.length > 0) {
            attachMutation.mutate({ sourceId: src.id, paths: picked });
          }
          return;
        }
        setAttachingSource(src);
        setAttachPathsText("");
        setAttachPresetLabel("");
      },
      onOpenManualAttach: (src) => {
        setAttachingSource(src);
        setAttachPathsText("");
        setAttachPresetLabel("");
      },
      onEditItem: (item) => setEditingItem(item),
      onEditSource: (src) => {
        setEditingSource(src);
        setSourceTitleDraft(src.title);
        setSourceCaptionDraft(src.caption);
        setSourceLinkDraft(src.first_chapter_url);
        setSourceSampleDraft(src.sample_video_path ?? "");
        setSourceProjectDraft(src.project_id ? String(src.project_id) : "");
      },
      onQuickItemStatus: (id, status) => quickItemStatusMutation.mutate({ id, status }),
      onQuickSourceStatus: (id, status) => quickSourceStatusMutation.mutate({ id, status }),
      onCopy: (text, key, label) => void handleCopy(text, key, label),
      onMoveOrder: (kind, id, direction) =>
        moveOrderMutation.mutate({
          kind,
          id,
          direction,
          project_id: projectFilter,
        }),
      onRequestDeleteItem: (item) => {
        setDeleteCleanAll(true);
        setDeleteDialog({
          mode: "single_item",
          item,
          itemIds: [item.id],
          sourceIds: [],
          hasQueuedItems: item.status === "queued",
        });
      },
      onRequestDeleteSource: (src) => {
        setDeleteCleanAll(true);
        setDeleteDialog({
          mode: "single_source",
          source: src,
          itemIds: [],
          sourceIds: [src.id],
          hasQueuedItems: false,
        });
      },
    }),
    [
      attachMutation,
      handleCopy,
      moveOrderMutation,
      playableVideos,
      projectFilter,
      quickItemStatusMutation,
      quickSourceStatusMutation,
      toggleSelectKey,
    ],
  );

  const handleExportExcel = async (scope: "selected" | "filtered") => {
    setExportingExcel(true);
    try {
      const payload =
        scope === "selected"
          ? { item_ids: selectedItemIds, source_ids: selectedSourceIds, sort_by: sortBy }
          : {
              status: statusFilter,
              origin_mode: originFilter,
              preset_name: presetFilter,
              batch_id: batchFilter,
              project_id: projectFilter,
              search: debouncedSearch,
              sort_by: sortBy,
              include_waiting_sources: true,
            };
      await downloadContentExcel(payload);
      setBanner({ tone: "ok", text: "Đã xuất file Excel (.xlsx) đồng nhất theo danh sách!" });
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Lỗi xuất file Excel.",
      });
    } finally {
      setExportingExcel(false);
    }
  };

  const openBundleExportModal = (scope: "selected" | "filtered") => {
    setBundleTargetDir("");
    setBundlePrefixSeq(true);
    const activeProj = projects.find((p) => String(p.id) === projectFilter);
    setBundleExcelName(activeProj ? `${activeProj.name}.xlsx` : "");
    setBundleModal({ scope });
  };

  const handlePageChange = (nextPage: number) => {
    setPage(nextPage);
    topAnchorRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const handleResetFilters = () => {
    setStatusFilter("all");
    setOriginFilter("all");
    setPresetFilter("all");
    setBatchFilter("all");
    setProjectFilter("all");
    setSearchInput("");
    setDebouncedSearch("");
    setPage(1);
  };

  const isInitialLoading = unifiedQuery.isLoading && !unifiedData;

  return (
    <div ref={topAnchorRef} className="space-y-4">
      <ContentToolbar
        storageInfo={storageInfo}
        summary={summary}
        projects={projects}
        presets={unifiedData?.presets ?? []}
        batches={unifiedData?.batches ?? []}
        statusFilter={statusFilter}
        originFilter={originFilter}
        presetFilter={presetFilter}
        batchFilter={batchFilter}
        projectFilter={projectFilter}
        sortBy={sortBy}
        search={searchInput}
        viewMode={viewMode}
        pageEntriesCount={entries.length}
        allPageSelected={allPageSelected}
        totalFiltered={totalFiltered}
        exportingExcel={exportingExcel}
        isFetching={unifiedQuery.isFetching}
        hasActiveFilters={hasActiveFilters}
        onStatusChange={setStatusFilter}
        onOriginChange={setOriginFilter}
        onPresetChange={setPresetFilter}
        onBatchChange={setBatchFilter}
        onProjectChange={setProjectFilter}
        onSortChange={setSortBy}
        onSearchChange={setSearchInput}
        onViewModeChange={handleViewModeChange}
        onResetFilters={handleResetFilters}
        onToggleSelectPage={toggleSelectPage}
        onSelectUsedOnPage={selectUsedOnPage}
        onExportExcel={() => void handleExportExcel("filtered")}
        onOpenBundleExport={() => openBundleExportModal("filtered")}
        onRefresh={invalidate}
        onOpenCreate={() => setShowCreateModal(true)}
        onOpenStorageModal={() => setShowStorageModal(true)}
        onCreateProject={() => {
          setProjNameDraft("");
          setProjDescDraft("");
          setProjColorDraft(PROJECT_COLOR_PALETTE[projects.length % PROJECT_COLOR_PALETTE.length]);
          setProjectModal({ mode: "create" });
        }}
        onEditProject={(proj) => {
          setProjNameDraft(proj.name);
          setProjDescDraft(proj.description ?? "");
          setProjColorDraft(proj.color || PROJECT_COLOR_PALETTE[0]);
          setProjectModal({ mode: "edit", project: proj });
        }}
        onDeleteProject={(proj) => {
          setDeleteProjectContents(false);
          setDeleteProjectFiles(false);
          setDeleteProjectDialog(proj);
        }}
      />

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2 text-xs ${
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

      <ContentBulkBar
        selectedCount={selectedKeys.length}
        pageEntriesCount={entries.length}
        allPageSelected={allPageSelected}
        selectedItemIdsCount={selectedItemIds.length}
        projects={projects}
        bulkProjectTarget={bulkProjectTarget}
        copiedKey={copiedKey}
        exportingExcel={exportingExcel}
        isAssigningProject={bulkAssignProjectMutation.isPending}
        isUpdatingStatus={bulkStatusMutation.isPending}
        onToggleSelectPage={toggleSelectPage}
        onClearSelection={() => setSelectedKeys([])}
        onBulkProjectTargetChange={setBulkProjectTarget}
        onApplyBulkProject={() =>
          bulkAssignProjectMutation.mutate(bulkProjectTarget ? Number(bulkProjectTarget) : null)
        }
        onExportExcelSelected={() => void handleExportExcel("selected")}
        onOpenBundleSelected={() => openBundleExportModal("selected")}
        onCopyVideoPaths={() => {
          const paths = entries
            .filter(
              (e) =>
                e.kind === "item" &&
                e.item &&
                selectedItemIds.includes(e.item.id) &&
                e.item.video_path,
            )
            .map((e) => e.item!.video_path);
          if (paths.length > 0) {
            void handleCopy(paths.join("\n"), "bulk-vpaths", `${paths.length} đường dẫn video`);
          }
        }}
        onBulkStatus={(status) => bulkStatusMutation.mutate({ ids: selectedItemIds, status })}
        onRequestDelete={() => {
          const hasQueued = entries.some(
            (e) =>
              e.kind === "item" &&
              e.item &&
              selectedItemIds.includes(e.item.id) &&
              e.item.status === "queued",
          );
          setDeleteCleanAll(true);
          setDeleteDialog({
            mode: "bulk_mixed",
            itemIds: selectedItemIds,
            sourceIds: selectedSourceIds,
            hasQueuedItems: hasQueued,
          });
        }}
      />

      {/* Top Pagination Bar */}
      <ContentPagination
        page={currentPage}
        pageSize={pageSize}
        totalPages={totalPages}
        totalFiltered={totalFiltered}
        isFetching={unifiedQuery.isFetching}
        onPageChange={handlePageChange}
        onPageSizeChange={handlePageSizeChange}
      />

      {/* Main List */}
      {isInitialLoading ? (
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-12 text-center text-sm text-zinc-400">
          Đang tải Kho Content...
        </div>
      ) : entries.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-12 text-center">
          <Clapperboard className="h-10 w-10 text-zinc-600" />
          <h3 className="mt-3 text-base font-semibold text-zinc-200">
            Chưa có mục Content nào phù hợp
          </h3>
          <p className="mt-1 max-w-md text-xs text-zinc-400">
            {hasActiveFilters
              ? "Thử xóa bớt bộ lọc hoặc đổi dự án để xem các mục Content khác."
              : "Video được render từ Batch Preset và Auto Reels (cả Kiểu 1 và Kiểu 2 chờ gắn video) đều tập trung tại đây."}
          </p>
          <div className="mt-4 flex items-center gap-2">
            {hasActiveFilters && (
              <button
                type="button"
                onClick={handleResetFilters}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-4 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
              >
                Xóa bộ lọc
              </button>
            )}
            <button
              type="button"
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
            >
              <Plus className="h-4 w-4" />
              Thêm Content
            </button>
          </div>
        </div>
      ) : viewMode === "grid" ? (
        <div className="grid gap-3 xl:grid-cols-2 2xl:grid-cols-3">
          {entries.map((entry, idx) => {
            const seqNumber = pageOffset + idx + 1;
            return (
              <ContentCard
                key={entry.key}
                entry={entry}
                seqNumber={seqNumber}
                isFirstGlobal={seqNumber === 1}
                isLastGlobal={seqNumber >= totalFiltered}
                selected={selectedKeySet.has(entry.key)}
                sortBy={sortBy}
                backendBaseUrl={backendBaseUrl}
                copiedKey={copiedKey}
                isStatusPending={
                  quickItemStatusMutation.isPending || quickSourceStatusMutation.isPending
                }
                isAttachPending={attachMutation.isPending}
                isMovePending={moveOrderMutation.isPending}
                actions={entryActions}
              />
            );
          })}
        </div>
      ) : (
        <ContentTableView
          entries={entries}
          pageOffset={pageOffset}
          totalFiltered={totalFiltered}
          selectedKeySet={selectedKeySet}
          allPageSelected={allPageSelected}
          sortBy={sortBy}
          backendBaseUrl={backendBaseUrl}
          copiedKey={copiedKey}
          isStatusPending={
            quickItemStatusMutation.isPending || quickSourceStatusMutation.isPending
          }
          isMovePending={moveOrderMutation.isPending}
          onToggleSelectPage={toggleSelectPage}
          actions={entryActions}
        />
      )}

      {/* Bottom Pagination Bar */}
      {totalPages > 1 && (
        <ContentPagination
          page={currentPage}
          pageSize={pageSize}
          totalPages={totalPages}
          totalFiltered={totalFiltered}
          isFetching={unifiedQuery.isFetching}
          onPageChange={handlePageChange}
          onPageSizeChange={handlePageSizeChange}
        />
      )}

      {/* Modals */}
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

      {editingSource && (
        <ContentSourceEditModal
          source={editingSource}
          projects={projects}
          title={sourceTitleDraft}
          caption={sourceCaptionDraft}
          link={sourceLinkDraft}
          samplePath={sourceSampleDraft}
          projectId={sourceProjectDraft}
          isPending={saveSourceMutation.isPending}
          onTitleChange={setSourceTitleDraft}
          onCaptionChange={setSourceCaptionDraft}
          onLinkChange={setSourceLinkDraft}
          onSamplePathChange={setSourceSampleDraft}
          onProjectIdChange={setSourceProjectDraft}
          onSave={() => saveSourceMutation.mutate()}
          onClose={() => setEditingSource(null)}
        />
      )}

      {attachingSource && (
        <ContentAttachVideosModal
          source={attachingSource}
          pathsText={attachPathsText}
          presetLabel={attachPresetLabel}
          isPending={attachMutation.isPending}
          onPathsTextChange={setAttachPathsText}
          onPresetLabelChange={setAttachPresetLabel}
          onAttachPaths={(paths, presetName) =>
            attachMutation.mutate({ sourceId: attachingSource.id, paths, presetName })
          }
          onClose={() => setAttachingSource(null)}
        />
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

      {deleteDialog && (
        <ContentDeleteModal
          dialog={deleteDialog}
          cleanAll={deleteCleanAll}
          isPending={confirmDeleteMutation.isPending}
          onChangeCleanAll={setDeleteCleanAll}
          onConfirm={() => confirmDeleteMutation.mutate()}
          onClose={() => setDeleteDialog(null)}
        />
      )}

      {projectModal && (
        <ContentProjectEditModal
          mode={projectModal.mode}
          name={projNameDraft}
          description={projDescDraft}
          color={projColorDraft}
          isPending={saveProjectMutation.isPending}
          onNameChange={setProjNameDraft}
          onDescriptionChange={setProjDescDraft}
          onColorChange={setProjColorDraft}
          onSave={() => saveProjectMutation.mutate()}
          onClose={() => setProjectModal(null)}
        />
      )}

      {deleteProjectDialog && (
        <ContentProjectDeleteModal
          project={deleteProjectDialog}
          deleteContents={deleteProjectContents}
          deleteVideoFiles={deleteProjectFiles}
          isPending={deleteProjectMutation.isPending}
          onDeleteContentsChange={setDeleteProjectContents}
          onDeleteVideoFilesChange={setDeleteProjectFiles}
          onConfirm={() => deleteProjectMutation.mutate()}
          onClose={() => setDeleteProjectDialog(null)}
        />
      )}

      {bundleModal && (
        <ContentBundleExportModal
          scope={bundleModal.scope}
          selectedCount={selectedKeys.length}
          filteredCount={totalFiltered}
          targetDir={bundleTargetDir}
          excelName={bundleExcelName}
          prefixSeq={bundlePrefixSeq}
          isPending={exportBundleMutation.isPending}
          onTargetDirChange={setBundleTargetDir}
          onExcelNameChange={setBundleExcelName}
          onPrefixSeqChange={setBundlePrefixSeq}
          onConfirm={() => exportBundleMutation.mutate()}
          onClose={() => setBundleModal(null)}
        />
      )}

      <StorageLocationModal
        open={showStorageModal}
        storage={storageInfo}
        onClose={() => setShowStorageModal(false)}
        onUpdated={(res) => {
          setBanner({ tone: "ok", text: res.message });
          invalidate();
        }}
      />
    </div>
  );
}
