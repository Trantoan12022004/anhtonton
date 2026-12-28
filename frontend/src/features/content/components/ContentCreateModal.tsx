import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Film, Folder, FolderOpen, Link2, Plus, Search, X } from "lucide-react";
import {
  fetchMediaFolders,
  fetchVideos,
  formatDuration,
  formatFileSize,
} from "../../../shared/components/media";
import { createContentItem, fetchContentProjects } from "../api";
import type { ContentCreatePayload, ContentItem, ContentStatus } from "../types";

interface ContentCreateModalProps {
  backendBaseUrl: string;
  onClose: () => void;
  onCreated: (item: ContentItem) => void;
}

export function ContentCreateModal({
  backendBaseUrl,
  onClose,
  onCreated,
}: ContentCreateModalProps) {
  const [selectedFolderId, setSelectedFolderId] = useState<number | null>(null);
  const [videoSearch, setVideoSearch] = useState("");
  const [videoPath, setVideoPath] = useState("");
  const [title, setTitle] = useState("");
  const [caption, setCaption] = useState("");
  const [firstChapterUrl, setFirstChapterUrl] = useState("");
  const [presetName, setPresetName] = useState("");
  const [projectId, setProjectId] = useState<string>("");
  const [status, setStatus] = useState<ContentStatus>("ready");
  const [error, setError] = useState<string | null>(null);

  const projectsQuery = useQuery({
    queryKey: ["content-projects"],
    queryFn: fetchContentProjects,
  });
  const projects = projectsQuery.data ?? [];

  const foldersQuery = useQuery({
    queryKey: ["media-folders"],
    queryFn: fetchMediaFolders,
  });

  const folders = foldersQuery.data ?? [];

  useEffect(() => {
    if (selectedFolderId === null && folders.length > 0) {
      const reels = folders.find((f) => f.slug === "reels_download") ?? folders[0];
      setSelectedFolderId(reels.id);
    }
  }, [folders, selectedFolderId]);

  const videosQuery = useQuery({
    queryKey: ["content-picker-videos", selectedFolderId],
    queryFn: () => fetchVideos({ folderId: selectedFolderId ?? undefined, sortBy: "newest" }),
    enabled: selectedFolderId !== null,
  });

  const createMutation = useMutation({
    mutationFn: (payload: ContentCreatePayload) => createContentItem(payload),
    onSuccess: (created) => {
      onCreated(created);
    },
    onError: (err: Error) => {
      setError(err.message);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!videoPath.trim()) {
      setError("Vui lòng chọn một video từ thư viện hoặc nhập đường dẫn file video.");
      return;
    }
    createMutation.mutate({
      project_id: projectId ? Number(projectId) : null,
      title: title.trim(),
      video_path: videoPath.trim(),
      caption,
      first_chapter_url: firstChapterUrl.trim(),
      preset_name: presetName.trim() || null,
      origin_mode: "manual",
      status,
    });
  };

  const videos = useMemo(() => {
    const raw = videosQuery.data?.videos ?? [];
    const q = videoSearch.trim().toLowerCase();
    if (!q) return raw;
    return raw.filter((v) => v.name.toLowerCase().includes(q));
  }, [videosQuery.data?.videos, videoSearch]);

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div>
            <h2 className="text-base font-semibold text-white">Thêm Content thủ công</h2>
            <p className="text-xs text-zinc-400">
              Chọn video có sẵn trong Media Studio và nhập Caption / Link Chương 1 (tuỳ chọn).
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="grid flex-1 gap-4 overflow-y-auto p-5 lg:grid-cols-[1.15fr_1fr]">
          {/* Left: Video Picker from Media Folders */}
          <div className="flex flex-col space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-zinc-200">
                <Film className="h-3.5 w-3.5 text-indigo-400" />
                Chọn Video từ thư viện
              </span>
              <select
                value={selectedFolderId ?? ""}
                onChange={(e) => setSelectedFolderId(Number(e.target.value))}
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
              >
                {folders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name} ({f.video_count})
                  </option>
                ))}
              </select>
            </div>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
              <input
                type="text"
                value={videoSearch}
                onChange={(e) => setVideoSearch(e.target.value)}
                placeholder="Lọc nhanh tên file video..."
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-200 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="grid max-h-[340px] grid-cols-3 gap-2 overflow-y-auto pr-1 sm:grid-cols-4">
              {videosQuery.isLoading ? (
                <div className="col-span-full py-10 text-center text-xs text-zinc-500">
                  Đang tải danh sách video...
                </div>
              ) : videos.length === 0 ? (
                <div className="col-span-full flex flex-col items-center justify-center py-10 text-center text-xs text-zinc-500">
                  <Folder className="mb-1.5 h-6 w-6 text-zinc-700" />
                  Thư mục này chưa có video nào.
                </div>
              ) : (
                videos.map((v) => {
                  const selected = videoPath === v.path;
                  return (
                    <button
                      key={v.path}
                      type="button"
                      onClick={() => {
                        setVideoPath(v.path);
                        if (!title.trim()) {
                          setTitle(v.stem);
                        }
                      }}
                      className={`group relative overflow-hidden rounded-lg border text-left transition ${
                        selected
                          ? "border-indigo-500 ring-2 ring-indigo-500/50"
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
                      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent p-1.5">
                        <div className="truncate text-[10px] font-medium text-white">
                          {v.name}
                        </div>
                        <div className="text-[9px] text-zinc-300">
                          {formatDuration(v.duration_seconds)} · {formatFileSize(v.size_bytes)}
                        </div>
                      </div>
                    </button>
                  );
                })
              )}
            </div>

            <div>
              <label className="block text-[11px] font-medium text-zinc-400">
                Hoặc chọn / dán đường dẫn file video cục bộ
              </label>
              <div className="mt-1 flex gap-1.5">
                <input
                  type="text"
                  value={videoPath}
                  onChange={(e) => setVideoPath(e.target.value)}
                  placeholder="C:\...\video.mp4"
                  className="flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 font-mono text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
                />
                {window.desktopApi?.selectVideoFiles && (
                  <button
                    type="button"
                    onClick={async () => {
                      const picked = await window.desktopApi?.selectVideoFiles();
                      if (picked && picked[0]) {
                        setVideoPath(picked[0]);
                        if (!title.trim()) {
                          const stem = picked[0].split(/[\\/]/).pop()?.replace(/\.[^.]+$/, "") || "";
                          if (stem) setTitle(stem);
                        }
                      }
                    }}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                  >
                    <FolderOpen className="h-3.5 w-3.5" />
                    Chọn file
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Right: Content Metadata */}
          <div className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-zinc-300">Tiêu đề / Tên gợi nhớ</label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Tự lấy theo tên file video nếu để trống"
                className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="flex items-center justify-between text-xs font-medium text-zinc-300">
                <span>Caption đăng bài</span>
                <span className="text-[10px] text-zinc-500">{caption.length} ký tự</span>
              </label>
              <textarea
                rows={5}
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                placeholder="Nhập caption (có thể để trống giống Option 1)..."
                className="mt-1 w-full resize-none rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                <Link2 className="h-3.5 w-3.5 text-sky-400" />
                Link Chương 1
              </label>
              <input
                type="url"
                value={firstChapterUrl}
                onChange={(e) => setFirstChapterUrl(e.target.value)}
                placeholder="https://... (có thể để trống)"
                className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="block text-xs font-medium text-zinc-300">Nhãn Preset (tuỳ chọn)</label>
                <input
                  type="text"
                  value={presetName}
                  onChange={(e) => setPresetName(e.target.value)}
                  placeholder="VD: Preset Màu Nóng"
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300">Trạng thái</label>
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value as ContentStatus)}
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                >
                  <option value="ready">Sẵn sàng (ready)</option>
                  <option value="used">Đã dùng (used)</option>
                  <option value="archived">Lưu trữ (archived)</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300">Dự án (tuỳ chọn)</label>
              <select
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              >
                <option value="">Chưa phân loại</option>
                {projects.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>

            {error && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200">
                {error}
              </div>
            )}

            <div className="flex items-center justify-end gap-2 border-t border-zinc-800 pt-3">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
              >
                Huỷ
              </button>
              <button
                type="submit"
                disabled={createMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
              >
                <Plus className="h-3.5 w-3.5" />
                {createMutation.isPending ? "Đang lưu..." : "Lưu vào Kho Content"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
