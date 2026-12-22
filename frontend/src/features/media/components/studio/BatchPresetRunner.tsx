import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Clapperboard,
  Clock,
  Film,
  FolderKanban,
  FolderOpen,
  FolderPlus,
  Layers,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Sparkles,
  Square,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { getBackendBaseUrl } from "../../../../shared/api/client";
import { fetchContentProjects } from "../../../content/api";
import {
  VideoPreviewModal,
  createMediaFolder,
  fetchMediaFolders,
  fetchVideos,
  formatDuration,
  formatFileSize,
  type VideoFileItem,
} from "../../../../shared/components/media";
import {
  cancelBatchRenderJob,
  deleteBatchRenderJob,
  fetchActiveStudioJob,
  fetchBatchRenderJobDetail,
  fetchBatchRenderJobs,
  fetchStudioPresets,
  fetchStudioSettings,
  startBatchRenderJob,
} from "./api";
import type { BatchRenderItem, BatchRenderJob, StudioPresetItem } from "./types";

interface BatchPresetRunnerProps {
  onOpenContentTab?: () => void;
  onOpenPresetEditor?: () => void;
  onOpenSettingsTab?: () => void;
}

export function BatchPresetRunner({
  onOpenContentTab,
  onOpenPresetEditor,
  onOpenSettingsTab,
}: BatchPresetRunnerProps) {
  const queryClient = useQueryClient();
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8765");

  const [selectedFolderId, setSelectedFolderId] = useState<number | null>(null);
  const [includeSubfolders, setIncludeSubfolders] = useState(false);
  const [videoSearch, setVideoSearch] = useState("");
  const [selectedVideos, setSelectedVideos] = useState<
    { path: string; name: string; thumbnailUrl?: string; duration?: number | null }[]
  >([]);
  const [manualPathsText, setManualPathsText] = useState("");
  const [showManualInput, setShowManualInput] = useState(false);

  const [selectedPresetIds, setSelectedPresetIds] = useState<number[]>([]);

  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [previewState, setPreviewState] = useState<{
    videos: VideoFileItem[];
    index: number;
  } | null>(null);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);
  }, []);

  const foldersQuery = useQuery({
    queryKey: ["media-folders"],
    queryFn: fetchMediaFolders,
  });

  const folders = foldersQuery.data ?? [];

  useEffect(() => {
    if (folders.length === 0) {
      if (selectedFolderId !== null) setSelectedFolderId(null);
      return;
    }
    const exists = selectedFolderId !== null && folders.some((f) => f.id === selectedFolderId);
    if (!exists) {
      const reels = folders.find((f) => f.slug === "reels_download") ?? folders[0];
      setSelectedFolderId(reels.id);
    }
  }, [folders, selectedFolderId]);

  const activeFolder = useMemo(
    () => (selectedFolderId !== null ? folders.find((f) => f.id === selectedFolderId) ?? null : null),
    [folders, selectedFolderId],
  );

  const attachFolderMutation = useMutation({
    mutationFn: ({ name, dirPath }: { name: string; dirPath: string }) =>
      createMediaFolder(name, dirPath, { reuseExisting: true }),
    onSuccess: (folder) => {
      setSelectedFolderId(folder.id);
      setBanner({
        tone: "ok",
        text: `Đã chọn thư mục '${folder.name}' (${folder.dir_path}) — tìm thấy ${folder.video_count} video ở cấp ngoài.`,
      });
      void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
      void queryClient.invalidateQueries({ queryKey: ["batch-picker-videos"] });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: `Không mở được thư mục: ${err.message}` });
    },
  });

  const handlePickFolderFromDisk = async () => {
    try {
      let picked: string | null = null;
      if (window.desktopApi?.selectDirectory) {
        picked = await window.desktopApi.selectDirectory({
          title: "Chọn thư mục chứa video nguồn cho Option 1",
          defaultPath: activeFolder?.dir_path,
        });
      } else {
        picked = window.prompt(
          "Nhập đường dẫn thư mục chứa video trên máy:",
          activeFolder?.dir_path ?? "",
        );
      }
      if (!picked?.trim()) return;
      const cleaned = picked.trim();
      const folderName = cleaned.split(/[\\/]/).filter(Boolean).pop() ?? cleaned;
      attachFolderMutation.mutate({ name: folderName, dirPath: cleaned });
    } catch (err) {
      setBanner({
        tone: "error",
        text: `Không mở được hộp thoại chọn thư mục: ${(err as Error).message}`,
      });
    }
  };

  const handlePickVideoFilesFromDisk = async () => {
    try {
      if (!window.desktopApi?.selectVideoFiles) {
        setShowManualInput(true);
        return;
      }
      const pickedFiles = await window.desktopApi.selectVideoFiles({
        title: "Chọn 1 hoặc nhiều file video nguồn",
        defaultPath: activeFolder?.dir_path,
      });
      if (!pickedFiles || pickedFiles.length === 0) return;
      setSelectedVideos((prev) => {
        const map = new Map(prev.map((item) => [item.path.toLowerCase(), item]));
        for (const p of pickedFiles) {
          const cleaned = p.trim();
          if (!cleaned) continue;
          const key = cleaned.toLowerCase();
          if (!map.has(key)) {
            const name = cleaned.split(/[\\/]/).filter(Boolean).pop() ?? cleaned;
            map.set(key, { path: cleaned, name });
          }
        }
        return Array.from(map.values());
      });
      setBanner({
        tone: "ok",
        text: `Đã thêm ${pickedFiles.length} file video từ máy tính vào danh sách render.`,
      });
    } catch (err) {
      setBanner({
        tone: "error",
        text: `Không mở được hộp thoại chọn file video: ${(err as Error).message}`,
      });
    }
  };

  const videosQuery = useQuery({
    queryKey: ["batch-picker-videos", selectedFolderId, videoSearch, includeSubfolders],
    queryFn: () =>
      fetchVideos({
        folderId: selectedFolderId ?? undefined,
        search: videoSearch.trim() || undefined,
        sortBy: "newest",
        includeSubfolders,
      }),
    enabled: selectedFolderId !== null,
  });

  const presetsQuery = useQuery({
    queryKey: ["studio-presets"],
    queryFn: fetchStudioPresets,
  });

  const studioSettingsQuery = useQuery({
    queryKey: ["studio-settings"],
    queryFn: fetchStudioSettings,
  });

  const projectsQuery = useQuery({
    queryKey: ["content-projects"],
    queryFn: fetchContentProjects,
  });
  const projects = projectsQuery.data ?? [];

  const configuredConcurrency = studioSettingsQuery.data?.max_concurrent_video_jobs ?? 2;
  const [selectedConcurrency, setSelectedConcurrency] = useState<number>(2);
  const [concurrencyTouched, setConcurrencyTouched] = useState(false);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");

  useEffect(() => {
    if (studioSettingsQuery.data && !concurrencyTouched) {
      setSelectedConcurrency(studioSettingsQuery.data.max_concurrent_video_jobs ?? 2);
    }
  }, [studioSettingsQuery.data, concurrencyTouched]);

  const jobsQuery = useQuery({
    queryKey: ["studio-batch-jobs"],
    queryFn: () => fetchBatchRenderJobs(20),
  });

  const activeStudioJobQuery = useQuery({
    queryKey: ["studio-active-job"],
    queryFn: fetchActiveStudioJob,
    refetchInterval: (query) => (query.state.data?.active ? 2000 : 5000),
  });
  const anotherJobActive = Boolean(activeStudioJobQuery.data?.active);
  const activeJobLabel = activeStudioJobQuery.data?.label ?? null;

  const jobs = jobsQuery.data ?? [];

  // Auto-select newest job on initial load if none selected
  useEffect(() => {
    if (activeJobId === null && jobs.length > 0) {
      setActiveJobId(jobs[0].id);
    }
  }, [jobs, activeJobId]);

  const activeJobQuery = useQuery({
    queryKey: ["studio-batch-job", activeJobId],
    queryFn: () => fetchBatchRenderJobDetail(activeJobId!),
    enabled: activeJobId !== null,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === "queued" || st === "running" ? 1000 : false;
    },
  });

  const activeJob: BatchRenderJob | null =
    activeJobQuery.data ?? jobs.find((j) => j.id === activeJobId) ?? null;

  // Refresh job list & Content warehouse when active job finishes or is cancelled
  useEffect(() => {
    if (
      activeJob &&
      (activeJob.status === "completed" ||
        activeJob.status === "partial" ||
        activeJob.status === "failed" ||
        activeJob.status === "cancelled")
    ) {
      void queryClient.invalidateQueries({ queryKey: ["studio-batch-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
      void queryClient.invalidateQueries({ queryKey: ["content-items"] });
    }
  }, [activeJob?.status, activeJob?.completed_items, activeJob?.failed_items, queryClient]);

  const startBatchMutation = useMutation({
    mutationFn: () =>
      startBatchRenderJob({
        video_paths: selectedVideos.map((v) => v.path),
        preset_ids: selectedPresetIds,
        max_concurrency: selectedConcurrency,
        project_id: selectedProjectId ? Number(selectedProjectId) : null,
      }),
    onSuccess: (created) => {
      setActiveJobId(created.id);
      setBanner({
        tone: "ok",
        text: `Đã khởi chạy lô '${created.batch_slug}' gồm ${created.total_items} video (${selectedVideos.length} video × ${selectedPresetIds.length} preset). Kết quả sẽ tự động lưu vào Tab Content!`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-batch-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const cancelJobMutation = useMutation({
    mutationFn: cancelBatchRenderJob,
    onSuccess: (cancelled) => {
      setBanner({
        tone: "ok",
        text: `Đã hủy tiến trình '${cancelled.batch_slug}'. Các video chưa chạy đã dừng và giữ nguyên ${cancelled.completed_items} video đã hoàn thành.`,
      });
      queryClient.setQueryData(["studio-batch-job", cancelled.id], cancelled);
      void queryClient.invalidateQueries({ queryKey: ["studio-batch-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-batch-job", cancelled.id] });
      void queryClient.invalidateQueries({ queryKey: ["content-items"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteJobMutation = useMutation({
    mutationFn: deleteBatchRenderJob,
    onSuccess: (_data, deletedId) => {
      if (activeJobId === deletedId) {
        setActiveJobId(null);
      }
      void queryClient.invalidateQueries({ queryKey: ["studio-batch-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const presets = presetsQuery.data ?? [];
  const folderVideos = videosQuery.data?.videos ?? [];
  const selectedVideoPathSet = useMemo(
    () => new Set(selectedVideos.map((v) => v.path.toLowerCase())),
    [selectedVideos],
  );

  const hasHeavyAiSelected = useMemo(() => {
    return presets.some(
      (p) =>
        selectedPresetIds.includes(p.id) &&
        (p.enhance_mode === "ai_realesrgan" || p.subtitle_enabled),
    );
  }, [presets, selectedPresetIds]);

  const expectedOutputs = selectedVideos.length * selectedPresetIds.length;

  const toggleVideo = (v: VideoFileItem) => {
    const key = v.path.toLowerCase();
    setSelectedVideos((prev) => {
      if (prev.some((item) => item.path.toLowerCase() === key)) {
        return prev.filter((item) => item.path.toLowerCase() !== key);
      }
      return [
        ...prev,
        {
          path: v.path,
          name: v.name,
          thumbnailUrl: v.thumbnail_url,
          duration: v.duration_seconds,
        },
      ];
    });
  };

  const selectAllVisibleVideos = () => {
    setSelectedVideos((prev) => {
      const map = new Map(prev.map((item) => [item.path.toLowerCase(), item]));
      for (const v of folderVideos) {
        map.set(v.path.toLowerCase(), {
          path: v.path,
          name: v.name,
          thumbnailUrl: v.thumbnail_url,
          duration: v.duration_seconds,
        });
      }
      return Array.from(map.values());
    });
  };

  const handleAddManualPaths = () => {
    const lines = manualPathsText
      .split(/\r?\n/)
      .map((l) => l.trim().replace(/^"|"$/g, ""))
      .filter(Boolean);
    if (lines.length === 0) return;
    setSelectedVideos((prev) => {
      const map = new Map(prev.map((item) => [item.path, item]));
      for (const p of lines) {
        if (!map.has(p)) {
          const name = p.split(/[\\/]/).filter(Boolean).pop() ?? p;
          map.set(p, { path: p, name });
        }
      }
      return Array.from(map.values());
    });
    setManualPathsText("");
    setShowManualInput(false);
  };

  const togglePreset = (presetId: number) => {
    setSelectedPresetIds((prev) =>
      prev.includes(presetId)
        ? prev.filter((id) => id !== presetId)
        : [...prev, presetId],
    );
  };

  const openPresetPreview = (preset: StudioPresetItem) => {
    if (!preset.preview_stream_url || !preset.preview_thumbnail_url || !preset.preview_video_path) {
      return;
    }
    setPreviewState({
      videos: [
        {
          name: `Preview · ${preset.name}`,
          stem: preset.name,
          extension: "mp4",
          path: preset.preview_video_path,
          size_bytes: preset.preview_size_bytes,
          duration_seconds: preset.preview_duration_seconds,
          width: null,
          height: null,
          aspect_ratio: "9:16",
          fps: null,
          codec: null,
          modified_at: preset.updated_at,
          thumbnail_url: preset.preview_thumbnail_url,
          stream_url: preset.preview_stream_url,
        },
      ],
      index: 0,
    });
  };

  const openCompletedItemsPreview = (items: BatchRenderItem[], targetItemId: number) => {
    const playable = items.filter(
      (it) => it.status === "completed" && it.stream_url && it.thumbnail_url && it.output_video_path,
    );
    const idx = playable.findIndex((it) => it.id === targetItemId);
    if (idx === -1) return;
    setPreviewState({
      videos: playable.map((it) => ({
        name: it.output_filename || `${it.source_video_name} · ${it.preset_name}`,
        stem: it.output_filename || it.source_video_name,
        extension: "mp4",
        path: it.output_video_path!,
        size_bytes: it.size_bytes,
        duration_seconds: it.duration_seconds,
        width: it.width,
        height: it.height,
        aspect_ratio: it.width && it.height ? `${it.width}:${it.height}` : null,
        fps: null,
        codec: it.encoder_used,
        modified_at: it.updated_at,
        thumbnail_url: it.thumbnail_url!,
        stream_url: it.stream_url!,
      })),
      index: idx,
    });
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded-md bg-fuchsia-600/20 px-2 py-0.5 text-[11px] font-semibold text-fuchsia-300">
              Option 1
            </span>
            <h2 className="text-lg font-semibold text-white">
              Sản xuất Hàng Loạt theo Preset (N Video × M Preset)
            </h2>
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            Chọn nhiều video gốc và nhiều Preset đã thiết kế → hệ thống tự động render toàn bộ tổ hợp (VD: 2 video × 2 preset = 4 video) và lưu độc lập từng video vào{" "}
            <strong className="text-zinc-200">Tab Content</strong> (trống Caption &amp; Link Chương 1).
          </p>
        </div>

        {onOpenContentTab && (
          <button
            type="button"
            onClick={onOpenContentTab}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3.5 py-2 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25"
          >
            <Clapperboard className="h-4 w-4" />
            Mở Tab Content
          </button>
        )}
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/35 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* 2-Column Picker: Left Videos, Right Presets */}
      <div className="grid gap-4 xl:grid-cols-[1.2fr_1fr]">
        {/* Step 1: Select Videos */}
        <div className="flex flex-col space-y-3 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-indigo-600 text-[11px] font-bold text-white">
                1
              </span>
              <h3 className="text-sm font-semibold text-white">
                Chọn Video gốc ({selectedVideos.length} đã chọn)
              </h3>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={attachFolderMutation.isPending}
                onClick={() => void handlePickFolderFromDisk()}
                title="Mở hộp thoại Windows chọn thư mục video bất kỳ trên máy"
                className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1 text-[11px] font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
              >
                {attachFolderMutation.isPending ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <FolderPlus className="h-3 w-3" />
                )}
                Chọn thư mục...
              </button>
              <button
                type="button"
                onClick={() => void handlePickVideoFilesFromDisk()}
                title="Chọn trực tiếp 1 hoặc nhiều file video từ máy tính"
                className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/15 px-2 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25"
              >
                <Film className="h-3 w-3" />
                Chọn file...
              </button>
              <button
                type="button"
                onClick={selectAllVisibleVideos}
                className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
              >
                Chọn tất cả thư mục này
              </button>
              {selectedVideos.length > 0 && (
                <button
                  type="button"
                  onClick={() => setSelectedVideos([])}
                  className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-400 hover:text-white"
                >
                  Bỏ chọn
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowManualInput((prev) => !prev)}
                className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2 py-1 text-[11px] text-indigo-300 hover:bg-indigo-500/20"
              >
                <Plus className="h-3 w-3" />
                Đường dẫn tay
              </button>
            </div>
          </div>

          {showManualInput && (
            <div className="space-y-2 rounded-xl border border-indigo-500/30 bg-zinc-950 p-3">
              <textarea
                rows={3}
                value={manualPathsText}
                onChange={(e) => setManualPathsText(e.target.value)}
                placeholder={"Dán mỗi dòng 1 đường dẫn file video trên máy:\nC:\\Videos\\clip1.mp4\nC:\\Videos\\clip2.mp4"}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 font-mono text-[11px] text-zinc-200 focus:border-indigo-500 focus:outline-none"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowManualInput(false)}
                  className="rounded-md px-2.5 py-1 text-[11px] text-zinc-400 hover:text-white"
                >
                  Đóng
                </button>
                <button
                  type="button"
                  onClick={handleAddManualPaths}
                  className="rounded-md bg-indigo-600 px-3 py-1 text-[11px] font-medium text-white hover:bg-indigo-500"
                >
                  Thêm vào danh sách
                </button>
              </div>
            </div>
          )}

          {/* Folder selector & search */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={selectedFolderId ?? ""}
                onChange={(e) => {
                  const next = Number(e.target.value);
                  if (!Number.isNaN(next) && next > 0) {
                    setSelectedFolderId(next);
                  }
                }}
                className="max-w-[230px] rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
              >
                {folders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name} ({f.video_count} video)
                  </option>
                ))}
              </select>
              <div className="relative min-w-[140px] flex-1">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
                <input
                  type="text"
                  value={videoSearch}
                  onChange={(e) => setVideoSearch(e.target.value)}
                  placeholder="Lọc tên video..."
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <label
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-[11px] text-zinc-300 hover:border-zinc-700"
                title="Quét thêm video nằm trong các thư mục con (VD: batch_...)"
              >
                <input
                  type="checkbox"
                  checked={includeSubfolders}
                  onChange={(e) => setIncludeSubfolders(e.target.checked)}
                  className="h-3.5 w-3.5 accent-indigo-500"
                />
                Thư mục con
              </label>
              <button
                type="button"
                onClick={() => {
                  void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
                  void queryClient.invalidateQueries({ queryKey: ["batch-picker-videos"] });
                }}
                title="Quét lại danh sách video trong thư mục này"
                className="rounded-lg border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-400 hover:border-zinc-700 hover:text-white"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${videosQuery.isFetching || foldersQuery.isFetching ? "animate-spin" : ""}`}
                />
              </button>
            </div>

            {activeFolder && (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5 text-[11px] text-zinc-400">
                <span className="truncate font-mono text-zinc-300" title={activeFolder.dir_path}>
                  {activeFolder.dir_path}
                </span>
                <div className="flex shrink-0 items-center gap-2">
                  <span className="text-zinc-500">
                    {videosQuery.data?.total_count ?? activeFolder.video_count} video
                  </span>
                  {window.desktopApi && (
                    <button
                      type="button"
                      onClick={() => void window.desktopApi?.openLocalFolder(activeFolder.dir_path)}
                      className="inline-flex items-center gap-1 text-indigo-400 hover:text-indigo-300"
                    >
                      <FolderOpen className="h-3 w-3" />
                      Mở
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Video Grid Picker */}
          <div className="grid max-h-[300px] grid-cols-3 gap-2 overflow-y-auto pr-1 sm:grid-cols-4 md:grid-cols-5">
            {videosQuery.isLoading ? (
              <div className="col-span-full py-10 text-center text-xs text-zinc-500">
                Đang tải danh sách video...
              </div>
            ) : videosQuery.isError ? (
              <div className="col-span-full rounded-xl border border-rose-500/35 bg-rose-500/10 p-4 text-center text-xs text-rose-200">
                Không đọc được thư mục này: {(videosQuery.error as Error).message}
              </div>
            ) : folderVideos.length === 0 ? (
              <div className="col-span-full space-y-2 py-8 text-center text-xs text-zinc-500">
                <div>Không có video nào trong thư mục này.</div>
                {!includeSubfolders && (
                  <button
                    type="button"
                    onClick={() => setIncludeSubfolders(true)}
                    className="rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2.5 py-1 text-[11px] font-medium text-indigo-300 hover:bg-indigo-500/20"
                  >
                    Bật quét cả thư mục con
                  </button>
                )}
              </div>
            ) : (
              folderVideos.map((v) => {
                const checked = selectedVideoPathSet.has(v.path.toLowerCase());
                return (
                  <button
                    key={v.path}
                    type="button"
                    onClick={() => toggleVideo(v)}
                    className={`group relative overflow-hidden rounded-xl border text-left transition ${
                      checked
                        ? "border-indigo-500 ring-2 ring-indigo-500/60"
                        : "border-zinc-800 hover:border-zinc-600"
                    }`}
                  >
                    <div className="aspect-[9/14] w-full bg-zinc-950">
                      <img
                        src={`${backendBaseUrl}${v.thumbnail_url}`}
                        alt={v.name}
                        loading="lazy"
                        className="h-full w-full object-cover"
                      />
                    </div>
                    <div
                      className={`absolute left-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-md border text-[10px] font-bold ${
                        checked
                          ? "border-indigo-400 bg-indigo-600 text-white"
                          : "border-zinc-500 bg-black/60 text-transparent"
                      }`}
                    >
                      ✓
                    </div>
                    <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent p-1.5">
                      <div className="truncate text-[10px] font-medium text-white" title={v.name}>
                        {v.name}
                      </div>
                      <div className="text-[9px] text-zinc-300">
                        {formatDuration(v.duration_seconds)}
                      </div>
                    </div>
                  </button>
                );
              })
            )}
          </div>

          {/* Selected Video Chips */}
          {selectedVideos.length > 0 && (
            <div className="flex flex-wrap gap-1.5 border-t border-zinc-800 pt-2.5">
              {selectedVideos.map((v) => (
                <span
                  key={v.path}
                  className="inline-flex max-w-[220px] items-center gap-1 rounded-full border border-indigo-500/35 bg-indigo-500/10 px-2.5 py-0.5 text-[11px] text-indigo-200"
                >
                  <Film className="h-3 w-3 shrink-0" />
                  <span className="truncate">{v.name}</span>
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedVideos((prev) => prev.filter((item) => item.path !== v.path))
                    }
                    className="ml-0.5 text-indigo-300 hover:text-white"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Step 2: Select Presets */}
        <div className="flex flex-col space-y-3 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-fuchsia-600 text-[11px] font-bold text-white">
                2
              </span>
              <h3 className="text-sm font-semibold text-white">
                Chọn Preset áp dụng ({selectedPresetIds.length} đã chọn)
              </h3>
            </div>
            <div className="flex items-center gap-1.5">
              {presets.length > 0 && (
                <button
                  type="button"
                  onClick={() =>
                    setSelectedPresetIds(
                      selectedPresetIds.length === presets.length ? [] : presets.map((p) => p.id),
                    )
                  }
                  className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                >
                  {selectedPresetIds.length === presets.length ? "Bỏ chọn hết" : "Chọn tất cả"}
                </button>
              )}
              {onOpenPresetEditor && (
                <button
                  type="button"
                  onClick={onOpenPresetEditor}
                  className="rounded-md border border-fuchsia-500/40 bg-fuchsia-500/10 px-2 py-1 text-[11px] text-fuchsia-300 hover:bg-fuchsia-500/20"
                >
                  + Sửa / Tạo Preset
                </button>
              )}
            </div>
          </div>

          <div className="max-h-[340px] flex-1 space-y-2 overflow-y-auto pr-1">
            {presetsQuery.isLoading ? (
              <div className="py-10 text-center text-xs text-zinc-500">Đang tải Presets...</div>
            ) : presets.length === 0 ? (
              <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-800 py-10 text-center text-xs text-zinc-400">
                <Sparkles className="mb-2 h-6 w-6 text-zinc-600" />
                Chưa có Preset nào. Hãy sang mục <strong>Canvas &amp; Preset Editor</strong> để tạo Preset trước.
              </div>
            ) : (
              presets.map((preset) => {
                const checked = selectedPresetIds.includes(preset.id);
                return (
                  <div
                    key={preset.id}
                    onClick={() => togglePreset(preset.id)}
                    className={`flex cursor-pointer items-center justify-between gap-3 rounded-xl border p-3 transition ${
                      checked
                        ? "border-fuchsia-500 bg-fuchsia-500/10 ring-1 ring-fuchsia-500/40"
                        : "border-zinc-800 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePreset(preset.id)}
                        onClick={(e) => e.stopPropagation()}
                        className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 text-fuchsia-600"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-xs font-semibold text-white">
                          {preset.name}
                        </div>
                        <div className="mt-1 flex flex-wrap gap-1 text-[10px] text-zinc-400">
                          {preset.filter_name && (
                            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-300">
                              Filter: {preset.filter_name}
                            </span>
                          )}
                          <span className="rounded bg-zinc-800 px-1.5 py-0.5">
                            Zoom {preset.zoom_percent}%
                          </span>
                          <span className="rounded bg-zinc-800 px-1.5 py-0.5">
                            {preset.speed}x
                          </span>
                          {preset.enhance_mode !== "none" && (
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                              {preset.enhance_mode === "ai_realesrgan" ? "AI 2x" : "HD Fast"}
                            </span>
                          )}
                          {preset.subtitle_enabled && (
                            <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-sky-300">
                              Sub EN
                            </span>
                          )}
                          {preset.outro_name && (
                            <span className="rounded bg-violet-500/15 px-1.5 py-0.5 text-violet-300">
                              Outro: {preset.outro_name}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {preset.preview_stream_url && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openPresetPreview(preset);
                        }}
                        className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
                      >
                        <Play className="h-3 w-3 fill-current" />
                        Preview
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* Launch Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-indigo-500/35 bg-gradient-to-r from-indigo-950/60 via-zinc-900 to-fuchsia-950/40 p-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-white">
            <Layers className="h-4 w-4 text-fuchsia-400" />
            <span>
              {selectedVideos.length} video × {selectedPresetIds.length} preset ={" "}
              <span className="text-fuchsia-300">{expectedOutputs} video mới</span>
            </span>
          </div>
          <div className="text-xs text-zinc-400">
            Mỗi video render xong sẽ lưu thành 1 dòng độc lập trong Tab Content (để trống Caption &amp; Link Chương 1).
            {hasHeavyAiSelected && (
              <span className="ml-1.5 text-amber-300">
                (Model AI Upscale / phụ đề tự xếp hàng 1 luồng để chạy mượt; các bước khác vẫn chạy {configuredConcurrency} luồng)
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200">
            <FolderKanban className="h-3.5 w-3.5 text-indigo-400" />
            <select
              value={selectedProjectId}
              onChange={(e) => setSelectedProjectId(e.target.value)}
              className="max-w-[160px] bg-transparent text-xs text-zinc-100 focus:outline-none"
            >
              <option value="" className="bg-zinc-900">
                Dự án: Chưa gán
              </option>
              {projects
                .filter((p) => p.status === "active")
                .map((p) => (
                  <option key={p.id} value={String(p.id)} className="bg-zinc-900">
                    Dự án: {p.name}
                  </option>
                ))}
            </select>
          </div>

          <div className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200">
            <Settings className="h-3.5 w-3.5 text-indigo-400" />
            <select
              value={selectedConcurrency}
              onChange={(e) => {
                setConcurrencyTouched(true);
                setSelectedConcurrency(Number(e.target.value));
              }}
              className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-xs font-semibold text-white focus:border-indigo-500 focus:outline-none"
            >
              {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
                <option key={n} value={n}>
                  {n} luồng{n === configuredConcurrency ? " (Cài đặt)" : ""}
                </option>
              ))}
            </select>
            {onOpenSettingsTab && (
              <button
                type="button"
                onClick={onOpenSettingsTab}
                className="rounded border border-indigo-500/40 bg-indigo-500/15 px-1.5 py-0.5 text-[10px] font-medium text-indigo-200 hover:bg-indigo-500/25"
              >
                Cài đặt
              </button>
            )}
          </div>

          <button
            type="button"
            disabled={expectedOutputs === 0 || startBatchMutation.isPending || anotherJobActive}
            onClick={() => startBatchMutation.mutate()}
            title={
              anotherJobActive && activeJobLabel
                ? `Đang có ${activeJobLabel} chạy — chỉ cho phép 1 job chạy cùng lúc`
                : undefined
            }
            className="inline-flex items-center gap-2 rounded-xl bg-fuchsia-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-fuchsia-950/40 transition hover:bg-fuchsia-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {startBatchMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Play className="h-4 w-4 fill-current" />
            )}
            {anotherJobActive
              ? "Đang có 1 job chạy (Chờ hoàn tất)"
              : expectedOutputs > 0
                ? `Bắt đầu Render ${expectedOutputs} video`
                : "Chọn Video & Preset để bắt đầu"}
          </button>
        </div>
        {anotherJobActive && activeJobLabel && (
          <div className="w-full rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
            Đang có <strong>{activeJobLabel}</strong> hoạt động. Hệ thống chỉ cho phép chạy <strong>1 job cùng lúc</strong> để tránh tràn RAM và lỗi CMS — hãy chờ xong, Tạm dừng hoặc Hủy tiến trình đang chạy trước.
          </div>
        )}
      </div>

      {/* Live Progress & Batch History */}
      <div className="grid gap-4 xl:grid-cols-[280px_1fr]">
        {/* Left: Batch Job History */}
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-3.5">
          <div className="mb-2.5 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Lịch sử Lô Render ({jobs.length})
            </span>
            <button
              type="button"
              onClick={() => void queryClient.invalidateQueries({ queryKey: ["studio-batch-jobs"] })}
              className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${jobsQuery.isFetching ? "animate-spin" : ""}`} />
            </button>
          </div>

          <div className="max-h-[420px] space-y-1.5 overflow-y-auto pr-1">
            {jobs.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">
                Chưa có lô render nào.
              </div>
            ) : (
              jobs.map((job) => {
                const selected = activeJob?.id === job.id;
                const isRunning = job.status === "running" || job.status === "queued";
                return (
                  <div
                    key={job.id}
                    onClick={() => setActiveJobId(job.id)}
                    className={`group flex cursor-pointer items-center justify-between gap-2 rounded-xl border p-2.5 text-xs transition ${
                      selected
                        ? "border-indigo-500/70 bg-indigo-500/15"
                        : "border-zinc-800 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        {isRunning ? (
                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-400" />
                        ) : job.status === "completed" ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        ) : job.status === "cancelled" ? (
                          <XCircle className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                        ) : (
                          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                        )}
                        <span className="truncate font-medium text-zinc-100">
                          {job.batch_slug}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between text-[10px] text-zinc-400">
                        <span>
                          {job.completed_items}/{job.total_items} xong
                          {job.failed_items > 0 ? ` · ${job.failed_items} lỗi` : ""}
                        </span>
                        <span>{Math.round(job.overall_progress_percent)}%</span>
                      </div>
                    </div>

                    {isRunning ? (
                      <button
                        type="button"
                        disabled={cancelJobMutation.isPending}
                        onClick={(e) => {
                          e.stopPropagation();
                          cancelJobMutation.mutate(job.id);
                        }}
                        title="Hủy tiến trình đang chạy"
                        className="rounded p-1 text-rose-400 hover:bg-rose-500/20 hover:text-rose-200 disabled:opacity-50"
                      >
                        <Square className="h-3 w-3 fill-current" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteJobMutation.mutate(job.id);
                        }}
                        title="Xóa khỏi lịch sử"
                        className="rounded p-1 text-zinc-500 opacity-0 hover:bg-rose-500/20 hover:text-rose-300 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Active Job Detail & Real-time Item Progress */}
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          {!activeJob ? (
            <div className="flex h-full min-h-[220px] flex-col items-center justify-center text-center text-xs text-zinc-500">
              <Clock className="mb-2 h-7 w-7 text-zinc-700" />
              Chọn video &amp; Preset rồi bấm <strong>Bắt đầu Render</strong> để theo dõi tiến độ từng video tại đây.
            </div>
          ) : (
            <div className="space-y-4">
              {/* Job Summary & Overall Progress Bar */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-white">{activeJob.batch_slug}</h3>
                    <JobStatusBadge status={activeJob.status} />
                  </div>
                  <div className="mt-1 text-[11px] text-zinc-400">
                    Hoàn thành: <strong className="text-emerald-300">{activeJob.completed_items}</strong> /{" "}
                    {activeJob.total_items}
                    {activeJob.failed_items > 0 && (
                      <>
                        {" "}· Lỗi: <strong className="text-rose-300">{activeJob.failed_items}</strong>
                      </>
                    )}{" "}
                    · {activeJob.max_concurrency} luồng song song
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {(activeJob.status === "queued" || activeJob.status === "running") && (
                    <button
                      type="button"
                      disabled={cancelJobMutation.isPending}
                      onClick={() => cancelJobMutation.mutate(activeJob.id)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/50 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/25 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {cancelJobMutation.isPending ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Square className="h-3 w-3 fill-current" />
                      )}
                      {cancelJobMutation.isPending ? "Đang hủy..." : "Hủy tiến trình"}
                    </button>
                  )}
                  {window.desktopApi && (
                    <button
                      type="button"
                      onClick={() => void window.desktopApi?.revealInExplorer(activeJob.output_dir)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                      Thư mục xuất
                    </button>
                  )}
                  {onOpenContentTab && activeJob.completed_items > 0 && (
                    <button
                      type="button"
                      onClick={onOpenContentTab}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                    >
                      <Clapperboard className="h-3.5 w-3.5" />
                      Xem trong Tab Content ({activeJob.completed_items})
                    </button>
                  )}
                </div>
              </div>

              {/* Overall Progress Bar */}
              <div>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="text-zinc-400">Tiến độ tổng lô render</span>
                  <span className="font-semibold text-indigo-300">
                    {activeJob.overall_progress_percent.toFixed(1)}%
                  </span>
                </div>
                <div className="h-2.5 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      activeJob.status === "failed"
                        ? "bg-rose-500"
                        : activeJob.status === "completed"
                          ? "bg-emerald-500"
                          : activeJob.status === "cancelled"
                            ? "bg-zinc-500"
                            : "bg-gradient-to-r from-indigo-500 to-fuchsia-500"
                    }`}
                    style={{ width: `${Math.min(100, Math.max(0, activeJob.overall_progress_percent))}%` }}
                  />
                </div>
              </div>

              {/* Per-Item List */}
              <div className="max-h-[420px] space-y-2.5 overflow-y-auto pr-1">
                {activeJob.items.map((item) => (
                  <div
                    key={item.id}
                    className="flex flex-col gap-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 sm:flex-row sm:items-center"
                  >
                    {/* Output Thumbnail */}
                    <button
                      type="button"
                      disabled={item.status !== "completed" || !item.stream_url}
                      onClick={() => openCompletedItemsPreview(activeJob.items, item.id)}
                      className="group/th relative h-16 w-11 shrink-0 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900 disabled:cursor-default"
                    >
                      {item.thumbnail_url ? (
                        <>
                          <img
                            src={`${backendBaseUrl}${item.thumbnail_url}`}
                            alt={item.output_filename || item.source_video_name}
                            className="h-full w-full object-cover transition-transform duration-200 group-hover/th:scale-110"
                          />
                          <div className="absolute inset-0 flex items-center justify-center bg-black/35 opacity-0 transition group-hover/th:opacity-100">
                            <Play className="h-4 w-4 fill-white text-white" />
                          </div>
                        </>
                      ) : (
                        <div className="flex h-full w-full items-center justify-center text-zinc-600">
                          {item.status === "running" ? (
                            <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                          ) : (
                            <Film className="h-4 w-4" />
                          )}
                        </div>
                      )}
                    </button>

                    {/* Item Details & Progress */}
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="truncate text-xs font-semibold text-white">
                          {item.source_video_name}
                        </span>
                        <span className="text-[11px] text-zinc-500">×</span>
                        <span className="rounded-full border border-fuchsia-500/35 bg-fuchsia-500/15 px-2 py-0.5 text-[10px] font-medium text-fuchsia-300">
                          {item.preset_name}
                        </span>
                        {item.content_item_id && (
                          <span className="rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                            Đã lưu Content #{item.content_item_id}
                          </span>
                        )}
                      </div>

                      {/* Progress Bar */}
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-800">
                          <div
                            className={`h-full rounded-full transition-all duration-300 ${
                              item.status === "failed"
                                ? "bg-rose-500"
                                : item.status === "completed"
                                  ? "bg-emerald-500"
                                  : item.status === "cancelled"
                                    ? "bg-zinc-600"
                                    : "bg-indigo-500"
                            }`}
                            style={{ width: `${Math.min(100, Math.max(0, item.progress_percent))}%` }}
                          />
                        </div>
                        <span className="w-11 text-right text-[11px] font-medium text-zinc-300">
                          {Math.round(item.progress_percent)}%
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                        <span
                          className={
                            item.status === "failed"
                              ? "text-rose-300"
                              : item.status === "completed"
                                ? "text-emerald-300"
                                : item.status === "cancelled"
                                  ? "text-amber-300/90"
                                  : "text-zinc-400"
                          }
                        >
                          {item.error_message || item.progress_message || item.status}
                        </span>
                        {item.status === "completed" && (
                          <span className="text-[10px] text-zinc-500">
                            {formatDuration(item.duration_seconds)} · {formatFileSize(item.size_bytes)}
                            {item.encoder_used ? ` · ${item.encoder_used}` : ""}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Item Actions */}
                    <div className="flex shrink-0 items-center gap-1.5">
                      {item.status === "completed" && item.stream_url && (
                        <button
                          type="button"
                          onClick={() => openCompletedItemsPreview(activeJob.items, item.id)}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-600/20 px-2.5 py-1.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-600/35"
                        >
                          <Play className="h-3 w-3 fill-current" />
                          Xem
                        </button>
                      )}
                      {window.desktopApi && item.output_video_path && (
                        <button
                          type="button"
                          onClick={() =>
                            void window.desktopApi?.revealInExplorer(item.output_video_path!)
                          }
                          title="Mở vị trí file trong Explorer"
                          className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                        >
                          <FolderOpen className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Shared Video Preview Modal */}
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

function JobStatusBadge({ status }: { status: BatchRenderJob["status"] }) {
  const styles: Record<BatchRenderJob["status"], { label: string; cls: string }> = {
    queued: { label: "Đang chờ", cls: "border-zinc-700 bg-zinc-800 text-zinc-300" },
    running: { label: "Đang render", cls: "border-indigo-500/40 bg-indigo-500/15 text-indigo-300" },
    completed: { label: "Hoàn thành", cls: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" },
    partial: { label: "Hoàn thành 1 phần", cls: "border-amber-500/40 bg-amber-500/15 text-amber-300" },
    failed: { label: "Thất bại", cls: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
    cancelled: { label: "Đã hủy", cls: "border-zinc-600 bg-zinc-800 text-zinc-300" },
  };
  const info = styles[status];
  return (
    <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${info.cls}`}>
      {info.label}
    </span>
  );
}
