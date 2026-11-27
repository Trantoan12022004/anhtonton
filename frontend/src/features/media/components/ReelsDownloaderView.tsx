import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  Film,
  FolderCog,
  FolderOpen,
  Play,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { getBackendBaseUrl } from "../../../shared/api/client";
import {
  VideoPreviewModal,
  fetchDownloadJobs,
  fetchMediaSettings,
  formatDuration,
  formatFileSize,
  startVideoDownload,
  updateMediaSettings,
  type DownloadItem,
  type NamingMode,
  type VideoFileItem,
} from "../../../shared/components/media";

interface ReelsDownloaderViewProps {
  onOpenFolderList: (dirPath?: string) => void;
}

const NAMING_MODES: Array<{ value: NamingMode; label: string; hint: string }> = [
  {
    value: "continue",
    label: "Tiếp nối STT (Khuyên dùng)",
    hint: "Tự tìm số lớn nhất trong thư mục rồi đánh số tiếp (VD đã có 1..5 -> 6.mp4, 7.mp4...)",
  },
  {
    value: "batch_folder",
    label: "Thư mục con theo đợt",
    hint: "Tạo thư mục batch_YYYYMMDD_HHMMSS và lưu 1.mp4, 2.mp4... bên trong",
  },
  {
    value: "overwrite",
    label: "Đánh số từ 1.mp4 (Ghi đè)",
    hint: "Đặt tên 1.mp4, 2.mp4... trực tiếp trong thư mục đích (ghi đè nếu trùng)",
  },
];

export function ReelsDownloaderView({ onOpenFolderList }: ReelsDownloaderViewProps) {
  const queryClient = useQueryClient();
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8765");
  const [urlsText, setUrlsText] = useState("");
  const [namingMode, setNamingMode] = useState<NamingMode>("continue");
  const [customOutputDir, setCustomOutputDir] = useState<string | null>(null);
  const [customStartIndex, setCustomStartIndex] = useState<string>("");
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [previewIndex, setPreviewIndex] = useState<number | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);
  }, []);

  const settingsQuery = useQuery({
    queryKey: ["media-settings"],
    queryFn: fetchMediaSettings,
  });

  useEffect(() => {
    if (settingsQuery.data?.default_naming_mode) {
      setNamingMode(settingsQuery.data.default_naming_mode);
    }
  }, [settingsQuery.data?.default_naming_mode]);

  const jobsQuery = useQuery({
    queryKey: ["media-download-jobs"],
    queryFn: () => fetchDownloadJobs(15),
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      const hasRunning = list.some((j) => j.status === "pending" || j.status === "running");
      return hasRunning ? 1200 : 10000;
    },
  });

  const jobs = jobsQuery.data ?? [];
  const selectedJob = useMemo(() => {
    if (activeJobId !== null) {
      return jobs.find((j) => j.id === activeJobId) ?? jobs[0] ?? null;
    }
    return jobs[0] ?? null;
  }, [jobs, activeJobId]);

  // Refresh media folders & video list whenever a running download job finishes
  const prevStatusRef = useRef<string | null>(null);
  useEffect(() => {
    const cur = selectedJob?.status ?? null;
    if (
      prevStatusRef.current &&
      (prevStatusRef.current === "pending" || prevStatusRef.current === "running") &&
      cur &&
      cur !== "pending" &&
      cur !== "running"
    ) {
      void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
      void queryClient.invalidateQueries({ queryKey: ["media-videos"] });
    }
    prevStatusRef.current = cur;
  }, [selectedJob?.status, queryClient]);

  const parsedUrls = useMemo(
    () =>
      urlsText
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
    [urlsText],
  );

  const startDownloadMutation = useMutation({
    mutationFn: startVideoDownload,
    onSuccess: (job) => {
      setActiveJobId(job.id);
      setUrlsText("");
      setNotice({
        tone: "ok",
        text: `Đã tạo tiến trình tải #${job.id} (${job.total_items} link) -> ${job.output_dir}`,
      });
      void queryClient.invalidateQueries({ queryKey: ["media-download-jobs"] });
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const saveDefaultDirMutation = useMutation({
    mutationFn: (dir: string) => updateMediaSettings({ reels_download_dir: dir }),
    onSuccess: (cfg) => {
      setCustomOutputDir(null);
      setNotice({
        tone: "ok",
        text: `Đã đổi thư mục lưu mặc định sang: ${cfg.reels_download_dir}`,
      });
      void queryClient.invalidateQueries({ queryKey: ["media-settings"] });
      void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const handlePickOutputDir = async (asDefault: boolean) => {
    let picked: string | null = null;
    if (window.desktopApi) {
      picked = await window.desktopApi.selectDirectory();
    } else {
      picked = window.prompt(
        "Nhập đường dẫn thư mục lưu video:",
        customOutputDir ?? settingsQuery.data?.reels_download_dir ?? "",
      );
    }
    if (!picked?.trim()) return;
    if (asDefault) {
      saveDefaultDirMutation.mutate(picked.trim());
    } else {
      setCustomOutputDir(picked.trim());
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (parsedUrls.length === 0) return;
    const startIdx = customStartIndex.trim() ? Number(customStartIndex.trim()) : null;
    startDownloadMutation.mutate({
      urls: parsedUrls,
      output_dir: customOutputDir,
      naming_mode: namingMode,
      start_index: startIdx && startIdx >= 1 ? startIdx : null,
    });
  };

  // Build previewable list from completed items of the selected job
  const completedVideos: VideoFileItem[] = useMemo(() => {
    if (!selectedJob) return [];
    return selectedJob.items
      .filter((it) => it.status === "completed" && it.saved_path && it.thumbnail_url && it.stream_url)
      .map((it) => {
        const filename = it.saved_filename ?? `${it.index_number}.mp4`;
        const dotIdx = filename.lastIndexOf(".");
        return {
          name: filename,
          stem: dotIdx > 0 ? filename.slice(0, dotIdx) : filename,
          extension: dotIdx > 0 ? filename.slice(dotIdx) : ".mp4",
          path: it.saved_path!,
          size_bytes: it.size_bytes,
          duration_seconds: it.duration_seconds,
          width: it.width,
          height: it.height,
          aspect_ratio:
            it.width && it.height ? `${it.width}×${it.height}` : null,
          fps: null,
          codec: null,
          modified_at: it.updated_at,
          thumbnail_url: it.thumbnail_url!,
          stream_url: it.stream_url!,
        };
      });
  }, [selectedJob]);

  const openItemPreview = (item: DownloadItem) => {
    if (!item.saved_path) return;
    const idx = completedVideos.findIndex((v) => v.path === item.saved_path);
    if (idx >= 0) setPreviewIndex(idx);
  };

  const openLinkInApp = (url: string) => {
    if (window.desktopApi) {
      void window.desktopApi.openInAppBrowser(url, {
        title: "Facebook Reel",
        width: 1040,
        height: 760,
      });
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const effectiveDir = customOutputDir ?? settingsQuery.data?.reels_download_dir ?? "";

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Tải Reels Facebook (Chất lượng cao nhất)
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Nhập 1 hoặc nhiều link Reels (mỗi dòng 1 link) — tự tải chất lượng cao nhất qua yt-dlp + FFmpeg và đánh tên theo STT.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onOpenFolderList()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
        >
          <Film className="h-3.5 w-3.5 text-indigo-400" />
          Xem list video reels_download
        </button>
      </div>

      {notice && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            notice.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{notice.text}</span>
          <button type="button" onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* Download Input Form */}
      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/60 p-5"
      >
        <div>
          <div className="flex items-center justify-between">
            <label className="text-xs font-medium text-zinc-200">
              Danh sách link Reels / Video (mỗi dòng 1 link)
            </label>
            <span className="text-[11px] text-indigo-300">
              {parsedUrls.length} link sẵn sàng tải
            </span>
          </div>
          <textarea
            value={urlsText}
            onChange={(e) => setUrlsText(e.target.value)}
            rows={5}
            placeholder={
              "https://www.facebook.com/reel/1793608068422373\nhttps://www.facebook.com/reel/..."
            }
            className="mt-1.5 w-full rounded-xl border border-zinc-700 bg-zinc-950 p-3 font-mono text-xs text-zinc-100 placeholder-zinc-600 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        {/* Output directory & Naming Mode */}
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-zinc-300">Thư mục lưu video</span>
              <div className="flex items-center gap-1.5">
                {customOutputDir && (
                  <button
                    type="button"
                    onClick={() => setCustomOutputDir(null)}
                    className="text-[11px] text-zinc-400 hover:text-white"
                  >
                    Về mặc định
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => void handlePickOutputDir(false)}
                  className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800"
                >
                  <FolderOpen className="h-3 w-3" />
                  Chọn riêng đợt này
                </button>
                <button
                  type="button"
                  onClick={() => void handlePickOutputDir(true)}
                  className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2 py-1 text-[11px] text-indigo-200 hover:bg-indigo-500/20"
                >
                  <FolderCog className="h-3 w-3" />
                  Đổi mặc định
                </button>
              </div>
            </div>
            <div className="break-all rounded-lg border border-zinc-800 bg-zinc-900/80 px-2.5 py-2 font-mono text-[11px] text-zinc-300">
              {effectiveDir || "Đang tải..."}
            </div>
            <div className="flex items-center justify-between gap-2 pt-1 text-[11px] text-zinc-400">
              <span>STT bắt đầu tùy chỉnh (để trống = tự động):</span>
              <input
                type="number"
                min={1}
                value={customStartIndex}
                onChange={(e) => setCustomStartIndex(e.target.value)}
                placeholder="Auto"
                className="w-20 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-center text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="text-xs font-medium text-zinc-300">
              Chế độ đặt tên file theo STT link
            </div>
            <div className="space-y-1.5">
              {NAMING_MODES.map((m) => (
                <label
                  key={m.value}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2 text-xs transition ${
                    namingMode === m.value
                      ? "border-indigo-500/60 bg-indigo-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300 hover:bg-zinc-900"
                  }`}
                >
                  <input
                    type="radio"
                    name="namingMode"
                    checked={namingMode === m.value}
                    onChange={() => setNamingMode(m.value)}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="font-medium">{m.label}</div>
                    <div className="text-[10px] text-zinc-400">{m.hint}</div>
                  </div>
                </label>
              ))}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="text-[11px] text-zinc-500">
            API dùng chung cho các tính năng khác:{" "}
            <code className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-300">
              POST /api/v1/media/downloads
            </code>
          </div>
          <button
            type="submit"
            disabled={parsedUrls.length === 0 || startDownloadMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Download className="h-4 w-4" />
            {startDownloadMutation.isPending
              ? "Đang khởi tạo..."
              : `Bắt đầu tải (${parsedUrls.length} link)`}
          </button>
        </div>
      </form>

      {/* Active Job & History */}
      {jobs.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-[240px_1fr]">
          {/* Recent Jobs List */}
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
            <div className="mb-2 px-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
              Lịch sử đợt tải ({jobs.length})
            </div>
            <div className="space-y-1.5">
              {jobs.map((job) => {
                const active = selectedJob?.id === job.id;
                return (
                  <button
                    key={job.id}
                    type="button"
                    onClick={() => setActiveJobId(job.id)}
                    className={`w-full rounded-lg border p-2.5 text-left text-xs transition ${
                      active
                        ? "border-indigo-500/60 bg-indigo-500/15 text-white"
                        : "border-zinc-800/80 bg-zinc-950/60 text-zinc-300 hover:bg-zinc-900"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">Đợt #{job.id}</span>
                      <JobStatusPill status={job.status} />
                    </div>
                    <div className="mt-1 text-[10px] text-zinc-400">
                      {job.completed_items}/{job.total_items} xong
                      {job.failed_items > 0 ? ` · ${job.failed_items} lỗi` : ""}
                    </div>
                    <div className="mt-0.5 text-[10px] text-zinc-500">
                      {new Date(job.created_at).toLocaleString("vi-VN")}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Selected Job Details */}
          {selectedJob && (
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-white">
                      Tiến trình tải #{selectedJob.id}
                    </h3>
                    <JobStatusPill status={selectedJob.status} />
                  </div>
                  <div className="mt-0.5 break-all font-mono text-[10px] text-zinc-500">
                    {selectedJob.output_dir}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onOpenFolderList(selectedJob.output_dir)}
                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-2.5 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/20"
                  >
                    <Film className="h-3.5 w-3.5" />
                    Mở lưới video đợt này
                  </button>
                  {window.desktopApi && (
                    <button
                      type="button"
                      onClick={() =>
                        void window.desktopApi?.revealInExplorer(selectedJob.output_dir)
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                      Explorer
                    </button>
                  )}
                </div>
              </div>

              <div className="mt-3 space-y-2.5">
                {selectedJob.items.map((item) => (
                  <div
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800/80 bg-zinc-950/70 p-3 text-xs"
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-3">
                      {/* First-frame thumbnail preview with hover zoom */}
                      {item.status === "completed" && item.thumbnail_url ? (
                        <button
                          type="button"
                          onClick={() => openItemPreview(item)}
                          className="group relative h-14 w-10 shrink-0 overflow-hidden rounded-lg border border-zinc-700 bg-black"
                          title="Bấm để xem preview video"
                        >
                          <img
                            src={`${backendBaseUrl}${item.thumbnail_url}`}
                            alt=""
                            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-125"
                          />
                          <div className="absolute inset-0 flex items-center justify-center bg-black/40 opacity-0 transition group-hover:opacity-100">
                            <Play className="h-3.5 w-3.5 fill-white text-white" />
                          </div>
                        </button>
                      ) : (
                        <div className="flex h-14 w-10 shrink-0 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-900 font-mono text-xs font-semibold text-zinc-400">
                          #{item.index_number}
                        </div>
                      )}

                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-white">
                            {item.saved_filename ?? `${item.index_number}.mp4`}
                          </span>
                          <ItemStatusBadge status={item.status} progress={item.progress_percent} />
                          {item.width && item.height && (
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                              {item.width}×{item.height}
                            </span>
                          )}
                          {item.duration_seconds !== null && (
                            <span className="text-[10px] text-zinc-400">
                              {formatDuration(item.duration_seconds)}
                            </span>
                          )}
                          {item.size_bytes > 0 && (
                            <span className="text-[10px] text-zinc-400">
                              {formatFileSize(item.size_bytes)}
                            </span>
                          )}
                        </div>

                        <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-zinc-500">
                          <span className="truncate">{item.source_url}</span>
                          <button
                            type="button"
                            onClick={() => openLinkInApp(item.source_url)}
                            title="Mở link gốc trong cửa sổ Chromium nhỏ của app"
                            className="shrink-0 text-zinc-400 hover:text-indigo-300"
                          >
                            <ExternalLink className="h-3 w-3" />
                          </button>
                        </div>

                        {item.status === "downloading" && (
                          <div className="mt-2 h-1.5 w-full max-w-md overflow-hidden rounded-full bg-zinc-800">
                            <div
                              className="h-full bg-indigo-500 transition-all"
                              style={{ width: `${Math.max(4, item.progress_percent)}%` }}
                            />
                          </div>
                        )}

                        {item.error_message && (
                          <div className="mt-1 text-[11px] text-rose-300">
                            {item.error_message}
                          </div>
                        )}
                      </div>
                    </div>

                    {item.status === "completed" && item.saved_path && (
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => openItemPreview(item)}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-500"
                        >
                          <Play className="h-3 w-3" />
                          Xem preview
                        </button>
                        {window.desktopApi && (
                          <button
                            type="button"
                            onClick={() =>
                              void window.desktopApi?.revealInExplorer(item.saved_path!)
                            }
                            title="Mở vị trí file trong Windows Explorer"
                            className="rounded-lg border border-zinc-700 p-1.5 text-zinc-300 hover:bg-zinc-800"
                          >
                            <FolderOpen className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Preview Modal directly from download results */}
      {previewIndex !== null && (
        <VideoPreviewModal
          videos={completedVideos}
          currentIndex={previewIndex}
          backendBaseUrl={backendBaseUrl}
          onChangeIndex={setPreviewIndex}
          onClose={() => setPreviewIndex(null)}
        />
      )}
    </div>
  );
}

function JobStatusPill({ status }: { status: string }) {
  if (status === "completed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
        <CheckCircle2 className="h-3 w-3" /> Hoàn tất
      </span>
    );
  }
  if (status === "running" || status === "pending") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-indigo-500/20 px-2 py-0.5 text-[10px] font-medium text-indigo-300">
        <RefreshCw className="h-3 w-3 animate-spin" /> Đang tải
      </span>
    );
  }
  if (status === "partial") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 px-2 py-0.5 text-[10px] font-medium text-amber-300">
        <AlertTriangle className="h-3 w-3" /> Xong 1 phần
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2 py-0.5 text-[10px] font-medium text-rose-300">
      <XCircle className="h-3 w-3" /> Lỗi
    </span>
  );
}

function ItemStatusBadge({ status, progress }: { status: string; progress: number }) {
  if (status === "completed") {
    return <span className="text-[10px] font-medium text-emerald-400">Đã lưu</span>;
  }
  if (status === "downloading") {
    return (
      <span className="text-[10px] font-medium text-indigo-300">
        Đang tải {progress.toFixed(0)}%
      </span>
    );
  }
  if (status === "failed") {
    return <span className="text-[10px] font-medium text-rose-400">Thất bại</span>;
  }
  return (
    <span className="inline-flex items-center gap-0.5 text-[10px] text-zinc-500">
      <Clock className="h-2.5 w-2.5" /> Chờ tải
    </span>
  );
}
