import { useEffect, useRef, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  FolderOpen,
  Pencil,
  Trash2,
  X,
} from "lucide-react";
import { formatDuration, formatFileSize } from "./api";
import type { VideoFileItem } from "./types";

const SPEED_OPTIONS = [0.75, 1, 1.25, 1.5, 2];

interface VideoPreviewModalProps {
  videos: VideoFileItem[];
  currentIndex: number;
  backendBaseUrl: string;
  onChangeIndex: (nextIndex: number) => void;
  onClose: () => void;
  onRename?: (path: string, newName: string) => Promise<void>;
  onDelete?: (path: string) => Promise<void>;
}

export function VideoPreviewModal({
  videos,
  currentIndex,
  backendBaseUrl,
  onChangeIndex,
  onClose,
  onRename,
  onDelete,
}: VideoPreviewModalProps) {
  const video = videos[currentIndex];
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [speed, setSpeed] = useState(1);
  const [renaming, setRenaming] = useState(false);
  const [draftName, setDraftName] = useState(video?.stem ?? "");
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setRenaming(false);
    setDraftName(video?.stem ?? "");
    setActionError(null);
  }, [video?.path, video?.stem]);

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = speed;
    }
  }, [speed, video?.path]);

  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (renaming) return;
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowLeft" && currentIndex > 0) onChangeIndex(currentIndex - 1);
      if (e.key === "ArrowRight" && currentIndex < videos.length - 1) {
        onChangeIndex(currentIndex + 1);
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [currentIndex, videos.length, onChangeIndex, onClose, renaming]);

  if (!video) return null;

  const streamSrc = `${backendBaseUrl}${video.stream_url}`;
  const thumbSrc = `${backendBaseUrl}${video.thumbnail_url}`;

  const handleSaveRename = async () => {
    if (!onRename || !draftName.trim()) return;
    setBusy(true);
    setActionError(null);
    try {
      await onRename(video.path, draftName.trim());
      setRenaming(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Lỗi đổi tên file.");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!onDelete) return;
    if (!window.confirm(`Xóa vĩnh viễn video '${video.name}' khỏi máy?`)) return;
    setBusy(true);
    setActionError(null);
    try {
      await onDelete(video.path);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Lỗi xóa file.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl lg:flex-row"
      >
        {/* Video Player Area */}
        <div className="relative flex flex-1 flex-col items-center justify-center bg-black p-4">
          {currentIndex > 0 && (
            <button
              type="button"
              onClick={() => onChangeIndex(currentIndex - 1)}
              title="Video trước (←)"
              className="absolute left-3 top-1/2 z-10 -translate-y-1/2 rounded-full bg-black/70 p-2 text-zinc-200 hover:bg-indigo-600 hover:text-white"
            >
              <ChevronLeft className="h-5 w-5" />
            </button>
          )}

          <video
            key={video.path}
            ref={videoRef}
            src={streamSrc}
            poster={thumbSrc}
            controls
            autoPlay
            playsInline
            className="max-h-[75vh] w-full rounded-lg object-contain"
          />

          {currentIndex < videos.length - 1 && (
            <button
              type="button"
              onClick={() => onChangeIndex(currentIndex + 1)}
              title="Video tiếp theo (→)"
              className="absolute right-3 top-1/2 z-10 -translate-y-1/2 rounded-full bg-black/70 p-2 text-zinc-200 hover:bg-indigo-600 hover:text-white"
            >
              <ChevronRight className="h-5 w-5" />
            </button>
          )}

          {/* Speed Bar */}
          <div className="mt-3 flex items-center gap-1.5 text-xs">
            <span className="text-zinc-500">Tốc độ:</span>
            {SPEED_OPTIONS.map((sp) => (
              <button
                key={sp}
                type="button"
                onClick={() => setSpeed(sp)}
                className={`rounded-md px-2 py-0.5 font-medium transition ${
                  speed === sp
                    ? "bg-indigo-600 text-white"
                    : "bg-zinc-900 text-zinc-400 hover:text-white"
                }`}
              >
                {sp}x
              </button>
            ))}
            <span className="ml-3 text-zinc-500">
              {currentIndex + 1} / {videos.length}
            </span>
          </div>
        </div>

        {/* Side Metadata & Actions Panel */}
        <div className="flex w-full shrink-0 flex-col justify-between border-t border-zinc-800 bg-zinc-900/90 p-5 lg:w-80 lg:border-l lg:border-t-0">
          <div className="space-y-4">
            <div className="flex items-start justify-between gap-2">
              {renaming ? (
                <div className="flex flex-1 items-center gap-1.5">
                  <input
                    type="text"
                    value={draftName}
                    onChange={(e) => setDraftName(e.target.value)}
                    autoFocus
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void handleSaveRename();
                      if (e.key === "Escape") setRenaming(false);
                    }}
                    className="w-full rounded-lg border border-indigo-500 bg-zinc-950 px-2.5 py-1 text-xs text-white focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleSaveRename()}
                    className="rounded-lg bg-emerald-600 p-1.5 text-white hover:bg-emerald-500"
                  >
                    <Check className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : (
                <h3 className="break-all text-sm font-semibold text-white">{video.name}</h3>
              )}
              <button
                type="button"
                onClick={onClose}
                className="shrink-0 rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5 text-xs">
              <MetaRow
                label="Độ phân giải"
                value={
                  video.width && video.height
                    ? `${video.width} × ${video.height}${video.aspect_ratio ? ` (${video.aspect_ratio})` : ""}`
                    : "—"
                }
              />
              <MetaRow label="Thời lượng" value={formatDuration(video.duration_seconds)} />
              <MetaRow label="Dung lượng" value={formatFileSize(video.size_bytes)} />
              <MetaRow label="FPS" value={video.fps ? `${video.fps} fps` : "—"} />
              <MetaRow label="Codec" value={video.codec?.toUpperCase() ?? "—"} />
              <MetaRow
                label="Cập nhật"
                value={new Date(video.modified_at).toLocaleString("vi-VN")}
              />
            </div>

            <div>
              <div className="text-[11px] font-medium text-zinc-400">Đường dẫn cục bộ</div>
              <div className="mt-1 break-all rounded-lg border border-zinc-800 bg-zinc-950 p-2 font-mono text-[10px] text-zinc-400">
                {video.path}
              </div>
            </div>

            {actionError && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-200">
                {actionError}
              </div>
            )}
          </div>

          <div className="mt-4 space-y-2 border-t border-zinc-800 pt-4">
            {window.desktopApi && (
              <button
                type="button"
                onClick={() => void window.desktopApi?.revealInExplorer(video.path)}
                className="flex w-full items-center justify-center gap-2 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-100 hover:bg-zinc-700"
              >
                <FolderOpen className="h-4 w-4" />
                Mở trong Windows Explorer
              </button>
            )}

            <div className="grid grid-cols-2 gap-2">
              {onRename && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setDraftName(video.stem);
                    setRenaming(true);
                  }}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-zinc-200 hover:bg-zinc-800"
                >
                  <Pencil className="h-3.5 w-3.5" />
                  Đổi tên
                </button>
              )}
              {onDelete && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleDelete()}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300 hover:bg-rose-500/20"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Xóa video
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-zinc-500">{label}</span>
      <span className="font-medium text-zinc-200">{value}</span>
    </div>
  );
}
