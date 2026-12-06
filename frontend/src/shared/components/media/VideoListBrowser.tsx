import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Film,
  FolderOpen,
  Grid2x2,
  List,
  Play,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import { getBackendBaseUrl } from "../../api/client";
import {
  deleteVideos,
  fetchVideos,
  formatDuration,
  formatFileSize,
  renameVideo,
} from "./api";
import type { VideoFileItem } from "./types";
import { VideoPreviewModal } from "./VideoPreviewModal";
import { VideoThumbnailCard } from "./VideoThumbnailCard";

export interface VideoListBrowserProps {
  folderId?: number | null;
  folderSlug?: string | null;
  dirPath?: string | null;
  title?: string;
  headerActions?: React.ReactNode;
}

type SortKey = "newest" | "name" | "size" | "duration";

export function VideoListBrowser({
  folderId,
  folderSlug,
  dirPath,
  title,
  headerActions,
}: VideoListBrowserProps) {
  const queryClient = useQueryClient();
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8766");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("name");
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [hoverAutoPlay, setHoverAutoPlay] = useState(false);
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const [previewIndex, setPreviewIndex] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);
  }, []);

  useEffect(() => {
    setSelectedPaths([]);
    setPreviewIndex(null);
  }, [folderId, folderSlug, dirPath]);

  const videosQuery = useQuery({
    queryKey: ["media-videos", folderId, folderSlug, dirPath, search, sortBy],
    queryFn: () =>
      fetchVideos({
        folderId,
        folderSlug,
        dirPath,
        search,
        sortBy,
      }),
  });

  const invalidateMedia = () => {
    void queryClient.invalidateQueries({ queryKey: ["media-videos"] });
    void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
  };

  const deleteMutation = useMutation({
    mutationFn: (paths: string[]) => deleteVideos(paths),
    onSuccess: (res) => {
      setSelectedPaths([]);
      setPreviewIndex(null);
      setNotice(res.message);
      invalidateMedia();
    },
  });

  const renameMutation = useMutation({
    mutationFn: ({ path, newName }: { path: string; newName: string }) =>
      renameVideo(path, newName),
    onSuccess: () => {
      invalidateMedia();
    },
  });

  const data = videosQuery.data;
  const videos = data?.videos ?? [];

  const toggleSelect = (path: string) => {
    setSelectedPaths((prev) =>
      prev.includes(path) ? prev.filter((p) => p !== path) : [...prev, path],
    );
  };

  const allSelected =
    videos.length > 0 && videos.every((v) => selectedPaths.includes(v.path));

  const toggleSelectAll = () => {
    if (allSelected) {
      setSelectedPaths([]);
    } else {
      setSelectedPaths(videos.map((v) => v.path));
    }
  };

  const openPreview = (video: VideoFileItem) => {
    const idx = videos.findIndex((v) => v.path === video.path);
    if (idx >= 0) setPreviewIndex(idx);
  };

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            {title ?? data?.folder_name ?? "Danh sách Video"}
          </h2>
          <p className="mt-0.5 break-all font-mono text-[11px] text-zinc-500">
            {data?.dir_path ?? "Đang tải đường dẫn..."} ·{" "}
            <span className="font-sans text-zinc-400">
              {data?.total_count ?? 0} video ({formatFileSize(data?.total_size_bytes ?? 0)})
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {headerActions}
          {window.desktopApi && data?.dir_path && (
            <button
              type="button"
              onClick={() => void window.desktopApi?.revealInExplorer(data.dir_path)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
            >
              <FolderOpen className="h-3.5 w-3.5" />
              Mở thư mục
            </button>
          )}
          <button
            type="button"
            onClick={() => void videosQuery.refetch()}
            disabled={videosQuery.isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${videosQuery.isFetching ? "animate-spin" : ""}`} />
            Làm mới
          </button>
        </div>
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên video..."
              className="w-48 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortKey)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="name">Sắp xếp theo Tên / STT</option>
            <option value="newest">Mới nhất trước</option>
            <option value="size">Dung lượng lớn nhất</option>
            <option value="duration">Thời lượng dài nhất</option>
          </select>

          <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={hoverAutoPlay}
              onChange={(e) => setHoverAutoPlay(e.target.checked)}
            />
            <span>Phát thử khi di chuột</span>
          </label>
        </div>

        <div className="flex items-center gap-2">
          {videos.length > 0 && (
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-zinc-400">
              <input
                type="checkbox"
                checked={allSelected}
                onChange={toggleSelectAll}
              />
              <span>Chọn tất cả</span>
            </label>
          )}

          {selectedPaths.length > 0 && (
            <button
              type="button"
              onClick={() => {
                if (window.confirm(`Xóa vĩnh viễn ${selectedPaths.length} video đã chọn?`)) {
                  deleteMutation.mutate(selectedPaths);
                }
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-rose-500"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Xóa ({selectedPaths.length})
            </button>
          )}

          <div className="inline-flex rounded-lg border border-zinc-700 bg-zinc-950 p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              title="Dạng lưới preview"
              className={`rounded-md p-1.5 ${
                viewMode === "grid" ? "bg-indigo-600 text-white" : "text-zinc-400 hover:text-white"
              }`}
            >
              <Grid2x2 className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("list")}
              title="Dạng danh sách"
              className={`rounded-md p-1.5 ${
                viewMode === "list" ? "bg-indigo-600 text-white" : "text-zinc-400 hover:text-white"
              }`}
            >
              <List className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* Video Content */}
      {videosQuery.isLoading ? (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-10 text-center text-xs text-zinc-400">
          Đang quét danh sách video &amp; trích xuất metadata...
        </div>
      ) : videos.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-800 bg-zinc-900/30 p-12 text-center">
          <Film className="mx-auto h-9 w-9 text-zinc-600" />
          <div className="mt-3 text-sm font-medium text-zinc-200">
            Chưa có video nào trong thư mục này
          </div>
          <p className="mt-1 text-xs text-zinc-500">
            Chép file <code className="rounded bg-zinc-800 px-1">.mp4</code> vào thư mục hoặc dùng tính năng <strong>Tải Reels</strong> để lưu video vào đây.
          </p>
        </div>
      ) : viewMode === "grid" ? (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5">
          {videos.map((video) => (
            <VideoThumbnailCard
              key={video.path}
              video={video}
              backendBaseUrl={backendBaseUrl}
              hoverAutoPlay={hoverAutoPlay}
              selectable
              selected={selectedPaths.includes(video.path)}
              onToggleSelect={toggleSelect}
              onPreview={openPreview}
            />
          ))}
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                <th className="px-3 py-2.5" />
                <th className="px-3 py-2.5 font-medium">Video (Frame đầu)</th>
                <th className="px-3 py-2.5 font-medium">Độ phân giải</th>
                <th className="px-3 py-2.5 font-medium">Thời lượng</th>
                <th className="px-3 py-2.5 font-medium">Dung lượng</th>
                <th className="px-3 py-2.5 text-right font-medium">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/60">
              {videos.map((v) => (
                <tr key={v.path} className="group hover:bg-zinc-900/80">
                  <td className="px-3 py-2">
                    <input
                      type="checkbox"
                      checked={selectedPaths.includes(v.path)}
                      onChange={() => toggleSelect(v.path)}
                    />
                  </td>
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      onClick={() => openPreview(v)}
                      className="flex items-center gap-3 text-left"
                    >
                      <div className="relative h-14 w-10 shrink-0 overflow-hidden rounded-md bg-zinc-950">
                        <img
                          src={`${backendBaseUrl}${v.thumbnail_url}`}
                          alt=""
                          loading="lazy"
                          className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-125"
                        />
                      </div>
                      <div>
                        <div className="font-medium text-zinc-100 group-hover:text-indigo-300">
                          {v.name}
                        </div>
                        <div className="text-[10px] text-zinc-500">
                          {new Date(v.modified_at).toLocaleString("vi-VN")}
                        </div>
                      </div>
                    </button>
                  </td>
                  <td className="px-3 py-2 text-zinc-300">
                    {v.width && v.height ? `${v.width}×${v.height}` : "—"}
                    {v.aspect_ratio ? ` (${v.aspect_ratio})` : ""}
                  </td>
                  <td className="px-3 py-2 text-zinc-300">{formatDuration(v.duration_seconds)}</td>
                  <td className="px-3 py-2 text-zinc-300">{formatFileSize(v.size_bytes)}</td>
                  <td className="px-3 py-2 text-right">
                    <div className="inline-flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => openPreview(v)}
                        className="inline-flex items-center gap-1 rounded-lg bg-indigo-600/90 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-500"
                      >
                        <Play className="h-3 w-3" />
                        Xem
                      </button>
                      {window.desktopApi && (
                        <button
                          type="button"
                          onClick={() => void window.desktopApi?.revealInExplorer(v.path)}
                          title="Mở trong Windows Explorer"
                          className="rounded-lg border border-zinc-800 p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                        >
                          <FolderOpen className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Preview Modal */}
      {previewIndex !== null && (
        <VideoPreviewModal
          videos={videos}
          currentIndex={previewIndex}
          backendBaseUrl={backendBaseUrl}
          onChangeIndex={setPreviewIndex}
          onClose={() => setPreviewIndex(null)}
          onRename={async (path, newName) => {
            await renameMutation.mutateAsync({ path, newName });
          }}
          onDelete={async (path) => {
            await deleteMutation.mutateAsync([path]);
          }}
        />
      )}
    </div>
  );
}
