import { useEffect, useRef, useState } from "react";
import { Film, FolderOpen, Play } from "lucide-react";
import { formatDuration, formatFileSize } from "./api";
import type { VideoFileItem } from "./types";

interface VideoThumbnailCardProps {
  video: VideoFileItem;
  backendBaseUrl: string;
  hoverAutoPlay?: boolean;
  selectable?: boolean;
  selected?: boolean;
  onToggleSelect?: (path: string) => void;
  onPreview: (video: VideoFileItem) => void;
}

export function VideoThumbnailCard({
  video,
  backendBaseUrl,
  hoverAutoPlay = false,
  selectable = false,
  selected = false,
  onToggleSelect,
  onPreview,
}: VideoThumbnailCardProps) {
  const [thumbError, setThumbError] = useState(false);
  const [isPlayingHover, setIsPlayingHover] = useState(false);
  const hoverTimerRef = useRef<number | null>(null);

  const thumbSrc = `${backendBaseUrl}${video.thumbnail_url}`;
  const streamSrc = `${backendBaseUrl}${video.stream_url}`;

  useEffect(() => {
    setThumbError(false);
  }, [thumbSrc]);

  useEffect(() => {
    return () => {
      if (hoverTimerRef.current !== null) {
        window.clearTimeout(hoverTimerRef.current);
      }
    };
  }, []);

  const handleMouseEnter = () => {
    if (!hoverAutoPlay) return;
    hoverTimerRef.current = window.setTimeout(() => {
      setIsPlayingHover(true);
    }, 600);
  };

  const handleMouseLeave = () => {
    if (hoverTimerRef.current !== null) {
      window.clearTimeout(hoverTimerRef.current);
      hoverTimerRef.current = null;
    }
    setIsPlayingHover(false);
  };

  return (
    <div
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      className={`group relative flex flex-col overflow-hidden rounded-xl border bg-zinc-900/70 transition-all duration-300 ease-out hover:z-10 hover:scale-[1.04] hover:shadow-2xl hover:shadow-black/60 ${
        selected
          ? "border-indigo-500 ring-1 ring-indigo-500/60"
          : "border-zinc-800 hover:border-indigo-500/60"
      }`}
    >
      {/* Checkbox Overlay */}
      {selectable && onToggleSelect && (
        <label
          onClick={(e) => e.stopPropagation()}
          className="absolute left-2 top-2 z-20 flex h-6 w-6 cursor-pointer items-center justify-center rounded-md bg-black/60 backdrop-blur-xs transition hover:bg-black/80"
        >
          <input
            type="checkbox"
            checked={selected}
            onChange={() => onToggleSelect(video.path)}
            className="h-3.5 w-3.5 rounded border-zinc-500 bg-zinc-900 text-indigo-600"
          />
        </label>
      )}

      {/* First-frame preview area with hover zoom */}
      <button
        type="button"
        onClick={() => onPreview(video)}
        className="relative aspect-[9/14] w-full overflow-hidden bg-zinc-950 text-left focus:outline-none"
      >
        {!thumbError ? (
          <img
            key={thumbSrc}
            src={thumbSrc}
            alt={video.name}
            loading="lazy"
            onError={() => setThumbError(true)}
            className="h-full w-full object-cover transition-transform duration-300 ease-out group-hover:scale-110"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center bg-zinc-950 text-zinc-600">
            <Film className="h-10 w-10" />
          </div>
        )}

        {/* Optional muted hover preview video */}
        {isPlayingHover && (
          <video
            src={streamSrc}
            muted
            loop
            autoPlay
            playsInline
            className="absolute inset-0 h-full w-full object-cover"
          />
        )}

        {/* Dark gradient overlay + Play button on hover */}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/75 via-transparent to-black/20 opacity-80 transition-opacity group-hover:opacity-100" />

        <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition-all duration-200 group-hover:opacity-100">
          <div className="flex h-11 w-11 items-center justify-center rounded-full bg-indigo-600/90 text-white shadow-lg shadow-black/50 backdrop-blur-xs">
            <Play className="ml-0.5 h-5 w-5 fill-current" />
          </div>
        </div>

        {/* Top-right resolution badge */}
        {video.width && video.height && (
          <span className="pointer-events-none absolute right-2 top-2 rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-zinc-200 backdrop-blur-xs">
            {video.width}×{video.height}
          </span>
        )}

        {/* Bottom metadata strip */}
        <div className="pointer-events-none absolute inset-x-2 bottom-2 flex items-center justify-between text-[10px] font-medium text-zinc-200">
          <span className="rounded bg-black/75 px-1.5 py-0.5 backdrop-blur-xs">
            {formatDuration(video.duration_seconds)}
          </span>
          <span className="rounded bg-black/75 px-1.5 py-0.5 backdrop-blur-xs">
            {formatFileSize(video.size_bytes)}
          </span>
        </div>
      </button>

      {/* Footer info */}
      <div className="flex items-center justify-between gap-2 p-2.5">
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-medium text-zinc-100" title={video.name}>
            {video.name}
          </div>
          <div className="mt-0.5 truncate text-[10px] text-zinc-500">
            {video.aspect_ratio ? `${video.aspect_ratio}` : video.extension.toUpperCase()}
            {video.fps ? ` · ${Math.round(video.fps)} fps` : ""}
          </div>
        </div>

        {window.desktopApi && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              void window.desktopApi?.revealInExplorer(video.path);
            }}
            title="Mở vị trí file trong Windows Explorer"
            className="shrink-0 rounded-md p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
          >
            <FolderOpen className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );
}
