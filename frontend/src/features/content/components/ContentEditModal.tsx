import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Copy, ExternalLink, FolderOpen, Link2, Save, Sparkles, X } from "lucide-react";
import { fetchContentProjects, openUrlInAppBrowser, updateContentItem } from "../api";
import type { ContentItem, ContentStatus, ContentUpdatePayload } from "../types";

interface ContentEditModalProps {
  item: ContentItem;
  onClose: () => void;
  onSaved: (updated: ContentItem) => void;
}

export function ContentEditModal({ item, onClose, onSaved }: ContentEditModalProps) {
  const [title, setTitle] = useState(item.title);
  const [caption, setCaption] = useState(item.caption);
  const [firstChapterUrl, setFirstChapterUrl] = useState(item.first_chapter_url);
  const [presetName, setPresetName] = useState(item.preset_name ?? "");
  const [totalChapters, setTotalChapters] = useState(
    item.total_chapters !== null ? String(item.total_chapters) : "",
  );
  const [status, setStatus] = useState<ContentStatus>(item.status);
  const [projectId, setProjectId] = useState<string>(item.project_id ? String(item.project_id) : "");
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const projectsQuery = useQuery({
    queryKey: ["content-projects"],
    queryFn: fetchContentProjects,
  });
  const projects = projectsQuery.data ?? [];

  const updateMutation = useMutation({
    mutationFn: (payload: ContentUpdatePayload) => updateContentItem(item.id, payload),
    onSuccess: (updated) => onSaved(updated),
    onError: (err: Error) => setError(err.message),
  });

  const handleCopy = async (text: string, field: string) => {
    if (!text) return;
    await navigator.clipboard.writeText(text);
    setCopiedField(field);
    window.setTimeout(() => setCopiedField(null), 1500);
  };

  const handleAppendChapterLinkToCaption = () => {
    const link = firstChapterUrl.trim();
    if (!link) return;
    if (caption.includes(link)) return;
    setCaption((prev) => (prev.trim() ? `${prev.trim()}\n${link}` : link));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const parsedChapters = totalChapters.trim() === "" ? undefined : Number(totalChapters);
    if (parsedChapters !== undefined && (Number.isNaN(parsedChapters) || parsedChapters < 0)) {
      setError("Số chương phải là số nguyên >= 0.");
      return;
    }

    updateMutation.mutate({
      project_id: projectId ? Number(projectId) : null,
      clear_project: !projectId,
      title: title.trim() || item.video_stem || item.video_filename,
      caption,
      first_chapter_url: firstChapterUrl.trim(),
      preset_name: presetName.trim() || null,
      total_chapters: parsedChapters,
      status,
    });
  };

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div>
            <h2 className="text-base font-semibold text-white">Chỉnh sửa Content #{item.id}</h2>
            <p className="text-xs text-zinc-400">
              Cập nhật nhanh Caption, Link Chương 1 và trạng thái sử dụng.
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

        <form onSubmit={handleSubmit} className="space-y-4 overflow-y-auto p-5">
          <div>
            <label className="block text-xs font-medium text-zinc-300">Tiêu đề</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>

          {item.video_path && (
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-zinc-300">Đường dẫn file video</span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleCopy(item.video_path, "video_path")}
                    className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800 hover:text-white"
                  >
                    {copiedField === "video_path" ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-400" />
                        Đã copy
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        Copy đường dẫn
                      </>
                    )}
                  </button>
                  {window.desktopApi && item.video_exists && (
                    <button
                      type="button"
                      onClick={() => void window.desktopApi?.revealInExplorer(item.video_path)}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800 hover:text-white"
                    >
                      <FolderOpen className="h-3 w-3" />
                      Mở thư mục
                    </button>
                  )}
                </div>
              </div>
              <div
                className="mt-1.5 break-all rounded-lg bg-zinc-950 px-2.5 py-1.5 font-mono text-[11px] text-zinc-300"
                title={item.video_path}
              >
                {item.video_path}
              </div>
            </div>
          )}

          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="text-xs font-medium text-zinc-300">
                Caption ({caption.length} ký tự)
              </label>
              <div className="flex items-center gap-1.5">
                {firstChapterUrl.trim() && (
                  <button
                    type="button"
                    onClick={handleAppendChapterLinkToCaption}
                    className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2 py-1 text-[11px] text-indigo-300 hover:bg-indigo-500/20"
                  >
                    <Sparkles className="h-3 w-3" />
                    Ghép Link Chap 1 vào cuối
                  </button>
                )}
                <button
                  type="button"
                  disabled={!caption}
                  onClick={() => void handleCopy(caption, "caption")}
                  className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800 disabled:opacity-40"
                >
                  {copiedField === "caption" ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-400" />
                      Đã copy
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      Copy Caption
                    </>
                  )}
                </button>
              </div>
            </div>
            <textarea
              rows={6}
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="Nhập caption đăng Facebook Reels..."
              className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs leading-relaxed text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                <Link2 className="h-3.5 w-3.5 text-sky-400" />
                Link Chương 1
              </label>
              <div className="flex items-center gap-1.5">
                {firstChapterUrl.trim() && (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        void openUrlInAppBrowser(firstChapterUrl, "Kiểm tra Link Chương 1")
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-1 text-[11px] text-sky-300 hover:bg-sky-500/20"
                    >
                      <ExternalLink className="h-3 w-3" />
                      Mở trong App
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleCopy(firstChapterUrl, "link")}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                    >
                      {copiedField === "link" ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-400" />
                          Đã copy
                        </>
                      ) : (
                        <>
                          <Copy className="h-3 w-3" />
                          Copy
                        </>
                      )}
                    </button>
                  </>
                )}
              </div>
            </div>
            <input
              type="url"
              value={firstChapterUrl}
              onChange={(e) => setFirstChapterUrl(e.target.value)}
              placeholder="https://..."
              className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-medium text-zinc-300">Trạng thái</label>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as ContentStatus)}
                className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              >
                <option value="ready">Sẵn sàng</option>
                <option value="queued">Đang chờ đăng</option>
                <option value="used">Đã dùng</option>
                <option value="archived">Lưu trữ</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-zinc-300">Tên Preset</label>
              <input
                type="text"
                value={presetName}
                onChange={(e) => setPresetName(e.target.value)}
                placeholder="VD: Preset 1"
                className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-zinc-300">Số chương</label>
              <input
                type="number"
                min={0}
                value={totalChapters}
                onChange={(e) => setTotalChapters(e.target.value)}
                placeholder="—"
                className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">Dự án</label>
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

          {(item.source_reels_url || item.source_story_url) && (
            <div className="space-y-1.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3 text-[11px]">
              <div className="font-medium text-zinc-400">Nguồn gốc (Option 2)</div>
              {item.source_reels_url && (
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-zinc-400">Reels: {item.source_reels_url}</span>
                  <button
                    type="button"
                    onClick={() =>
                      void openUrlInAppBrowser(item.source_reels_url!, "Reels gốc")
                    }
                    className="shrink-0 text-sky-400 hover:text-sky-300"
                  >
                    Mở
                  </button>
                </div>
              )}
              {item.source_story_url && (
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-zinc-400">Truyện gốc: {item.source_story_url}</span>
                  <button
                    type="button"
                    onClick={() =>
                      void openUrlInAppBrowser(item.source_story_url!, "Link Truyện gốc")
                    }
                    className="shrink-0 text-sky-400 hover:text-sky-300"
                  >
                    Mở
                  </button>
                </div>
              )}
            </div>
          )}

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
              Đóng
            </button>
            <button
              type="submit"
              disabled={updateMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              <Save className="h-3.5 w-3.5" />
              {updateMutation.isPending ? "Đang lưu..." : "Lưu thay đổi"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
