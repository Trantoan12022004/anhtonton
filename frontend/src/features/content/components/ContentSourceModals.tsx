import { FolderPlus, Loader2, Save, X } from "lucide-react";
import type { ContentProject, ContentSource } from "../types";

interface ContentSourceEditModalProps {
  source: ContentSource;
  projects: ContentProject[];
  title: string;
  caption: string;
  link: string;
  samplePath: string;
  projectId: string;
  isPending: boolean;
  onTitleChange: (val: string) => void;
  onCaptionChange: (val: string) => void;
  onLinkChange: (val: string) => void;
  onSamplePathChange: (val: string) => void;
  onProjectIdChange: (val: string) => void;
  onSave: () => void;
  onClose: () => void;
}

export function ContentSourceEditModal({
  projects,
  title,
  caption,
  link,
  samplePath,
  projectId,
  isPending,
  onTitleChange,
  onCaptionChange,
  onLinkChange,
  onSamplePathChange,
  onProjectIdChange,
  onSave,
  onClose,
}: ContentSourceEditModalProps) {
  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
          <h3 className="text-base font-semibold text-white">Sửa nội dung chờ gắn video</h3>
          <button
            type="button"
            onClick={onClose}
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
              value={title}
              onChange={(e) => onTitleChange(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-300">Caption</span>
            <textarea
              rows={4}
              value={caption}
              onChange={(e) => onCaptionChange(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-300">Link Chương 1</span>
            <input
              type="text"
              value={link}
              onChange={(e) => onLinkChange(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-300">Dự án</span>
            <select
              value={projectId}
              onChange={(e) => onProjectIdChange(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            >
              <option value="">Chưa gán dự án</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-300">Đường dẫn video gốc (tùy chọn)</span>
            <input
              type="text"
              value={samplePath}
              onChange={(e) => onSamplePathChange(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
          >
            Huỷ
          </button>
          <button
            type="button"
            disabled={isPending}
            onClick={onSave}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
            Lưu thay đổi
          </button>
        </div>
      </div>
    </div>
  );
}

interface ContentAttachVideosModalProps {
  source: ContentSource;
  pathsText: string;
  presetLabel: string;
  isPending: boolean;
  onPathsTextChange: (val: string) => void;
  onPresetLabelChange: (val: string) => void;
  onAttachPaths: (paths: string[], presetName?: string) => void;
  onClose: () => void;
}

export function ContentAttachVideosModal({
  source,
  pathsText,
  presetLabel,
  isPending,
  onPathsTextChange,
  onPresetLabelChange,
  onAttachPaths,
  onClose,
}: ContentAttachVideosModalProps) {
  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
          <h3 className="text-base font-semibold text-white">
            Gắn video cho &ldquo;{source.title}&rdquo;
          </h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-3 text-xs">
          {window.desktopApi?.selectVideoFiles && (
            <button
              type="button"
              onClick={async () => {
                const picked = await window.desktopApi?.selectVideoFiles();
                if (picked && picked.length > 0) {
                  onAttachPaths(picked, presetLabel.trim() || undefined);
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
              value={pathsText}
              onChange={(e) => onPathsTextChange(e.target.value)}
              placeholder="C:\Videos\20261205_482917.mp4"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-300">Nhãn Preset / Ghi chú (tùy chọn)</span>
            <input
              type="text"
              value={presetLabel}
              onChange={(e) => onPresetLabelChange(e.target.value)}
              placeholder="VD: CapCut Ngoài"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
          >
            Huỷ
          </button>
          <button
            type="button"
            disabled={isPending}
            onClick={() => {
              const lines = pathsText
                .split(/\r?\n/)
                .map((s) => s.trim().replace(/^["']|["']$/g, ""))
                .filter(Boolean);
              if (lines.length === 0) return;
              onAttachPaths(lines, presetLabel.trim() || undefined);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-2 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
          >
            {isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <FolderPlus className="h-3.5 w-3.5" />
            )}
            Xác nhận gắn video
          </button>
        </div>
      </div>
    </div>
  );
}
