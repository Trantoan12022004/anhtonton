import { memo } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  BookOpen,
  Check,
  Copy,
  ExternalLink,
  Film,
  FolderOpen,
  FolderPlus,
  Link2,
  Pencil,
  Play,
  RotateCcw,
  Sparkles,
  Trash2,
  Video,
} from "lucide-react";
import { formatDuration, formatFileSize } from "../../../shared/components/media";
import { openUrlInAppBrowser } from "../api";
import { ITEM_STATUS_META, ORIGIN_META, SOURCE_STATUS_META } from "../constants";
import type {
  ContentItem,
  ContentSortBy,
  ContentSource,
  ContentSourceStatus,
  ContentStatus,
  UnifiedContentEntryOut,
} from "../types";

export interface ContentEntryActions {
  onToggleSelect: (key: string, shiftKey: boolean) => void;
  onPreviewRendered: (item: ContentItem) => void;
  onPreviewOriginalItem: (item: ContentItem) => void;
  onPreviewOriginalSource: (src: ContentSource) => void;
  onQuickPickAttach: (src: ContentSource) => void;
  onOpenManualAttach: (src: ContentSource) => void;
  onEditItem: (item: ContentItem) => void;
  onEditSource: (src: ContentSource) => void;
  onQuickItemStatus: (id: number, status: ContentStatus) => void;
  onQuickSourceStatus: (id: number, status: ContentSourceStatus) => void;
  onCopy: (text: string, key: string, label: string) => void;
  onMoveOrder: (kind: "item" | "source", id: number, direction: "up" | "down") => void;
  onRequestDeleteItem: (item: ContentItem) => void;
  onRequestDeleteSource: (src: ContentSource) => void;
}

interface ContentCardProps {
  entry: UnifiedContentEntryOut;
  seqNumber: number;
  isFirstGlobal: boolean;
  isLastGlobal: boolean;
  selected: boolean;
  sortBy: ContentSortBy;
  backendBaseUrl: string;
  copiedKey: string | null;
  isStatusPending: boolean;
  isAttachPending: boolean;
  isMovePending: boolean;
  actions: ContentEntryActions;
}

export const ContentCard = memo(function ContentCard({
  entry,
  seqNumber,
  isFirstGlobal,
  isLastGlobal,
  selected,
  sortBy,
  backendBaseUrl,
  copiedKey,
  isStatusPending,
  isAttachPending,
  isMovePending,
  actions,
}: ContentCardProps) {
  if (entry.kind === "waiting_source" && entry.source) {
    const src = entry.source;
    const st = SOURCE_STATUS_META[src.status];
    const og = ORIGIN_META[src.origin_mode];
    const isUsed = src.status === "used";

    return (
      <div
        className={`group flex flex-col overflow-hidden rounded-xl border bg-zinc-900/60 transition sm:flex-row ${
          selected
            ? "border-indigo-500 ring-1 ring-indigo-500/60"
            : "border-amber-500/30 hover:border-amber-500/55"
        }`}
      >
        {/* Left: Waiting Video Placeholder */}
        <div className="relative flex w-full shrink-0 flex-col items-center justify-center gap-2 border-b border-zinc-800 bg-zinc-950/90 p-3 text-center sm:w-36 sm:border-b-0 sm:border-r">
          <button
            type="button"
            aria-label="Chọn mục này"
            onClick={(e) => {
              e.stopPropagation();
              actions.onToggleSelect(entry.key, e.shiftKey);
            }}
            className="absolute left-1.5 top-1.5 z-20 flex h-5 w-5 cursor-pointer items-center justify-center rounded bg-black/70 hover:bg-black"
          >
            <input
              type="checkbox"
              checked={selected}
              readOnly
              tabIndex={-1}
              className="pointer-events-none h-3.5 w-3.5 rounded border-zinc-500 bg-zinc-900 accent-indigo-600"
            />
          </button>
          <span className="absolute right-1.5 top-1.5 rounded bg-zinc-800/90 px-1.5 py-0.5 font-mono text-[10px] font-bold text-zinc-200">
            #{seqNumber}
          </span>

          <div className="mt-3 flex h-10 w-10 items-center justify-center rounded-xl border border-dashed border-amber-500/50 bg-amber-500/10 text-amber-300">
            <Video className="h-5 w-5" />
          </div>
          <div>
            <div className="text-[11px] font-semibold text-amber-300">Chưa có video</div>
            <div className="text-[10px] text-zinc-500">Chờ gắn file render</div>
          </div>
          <button
            type="button"
            disabled={isAttachPending}
            onClick={() => actions.onQuickPickAttach(src)}
            className="inline-flex w-full items-center justify-center gap-1 rounded-lg bg-amber-600 px-2 py-1.5 text-[11px] font-semibold text-white transition hover:bg-amber-500 disabled:opacity-50"
          >
            <FolderPlus className="h-3.5 w-3.5" />
            Gắn video
          </button>
          {window.desktopApi && (
            <button
              type="button"
              onClick={() => actions.onOpenManualAttach(src)}
              className="text-[10px] text-zinc-400 underline-offset-2 hover:text-zinc-200 hover:underline"
            >
              Dán đường dẫn
            </button>
          )}
        </div>

        {/* Right: Details */}
        <div className="flex min-w-0 flex-1 flex-col justify-between p-3">
          <div className="space-y-2">
            <div>
              <div className="flex flex-wrap items-center gap-1">
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${st.badgeClass}`}
                >
                  <span className={`h-1.5 w-1.5 rounded-full ${st.dotClass}`} />
                  {st.label}
                </span>
                <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${og.badgeClass}`}>
                  {og.label}
                </span>
                {src.project_name && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[10px] font-medium text-zinc-200">
                    <span
                      className="h-1.5 w-1.5 rounded-full"
                      style={{ backgroundColor: src.project_color || "#6366F1" }}
                    />
                    {src.project_name}
                  </span>
                )}
                {src.total_chapters !== null && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] text-violet-300">
                    <BookOpen className="h-2.5 w-2.5" />
                    {src.total_chapters} ch
                  </span>
                )}
              </div>

              <div className="mt-1.5 flex items-baseline justify-between gap-2">
                <h3 className="truncate text-sm font-semibold text-white" title={src.title}>
                  {src.title}
                </h3>
                <span className="shrink-0 text-[10px] text-zinc-500">
                  {new Date(src.created_at).toLocaleDateString("vi-VN")}
                </span>
              </div>
            </div>

            {/* Compact Caption */}
            <div className="flex items-start justify-between gap-2 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5">
              {src.caption ? (
                <p className="line-clamp-2 min-w-0 flex-1 whitespace-pre-wrap break-words text-[11px] leading-relaxed text-zinc-300">
                  {src.caption}
                </p>
              ) : (
                <p className="flex-1 text-[11px] italic text-zinc-500">Chưa có caption</p>
              )}
              {src.caption && (
                <button
                  type="button"
                  onClick={() => actions.onCopy(src.caption, `scap-${src.id}`, "Caption")}
                  title="Copy Caption"
                  className="shrink-0 rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                >
                  {copiedKey === `scap-${src.id}` ? (
                    <Check className="h-3 w-3 text-emerald-400" />
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                </button>
              )}
            </div>

            {/* Compact Chapter 1 Link */}
            <div className="flex items-center justify-between gap-1.5 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5 text-[11px]">
              <Link2 className="h-3 w-3 shrink-0 text-sky-400" />
              {src.first_chapter_url ? (
                <>
                  <button
                    type="button"
                    onClick={() =>
                      void openUrlInAppBrowser(src.first_chapter_url, `Chương 1 — ${src.title}`)
                    }
                    title={src.first_chapter_url}
                    className="min-w-0 flex-1 truncate text-left text-sky-300 hover:text-sky-200 hover:underline"
                  >
                    {src.first_chapter_url}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      actions.onCopy(src.first_chapter_url, `surl-${src.id}`, "Link Chương 1")
                    }
                    title="Copy Link Chương 1"
                    className="shrink-0 rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                  >
                    {copiedKey === `surl-${src.id}` ? (
                      <Check className="h-3 w-3 text-emerald-400" />
                    ) : (
                      <Copy className="h-3 w-3" />
                    )}
                  </button>
                </>
              ) : (
                <span className="flex-1 italic text-zinc-500">Chưa có Link Chương 1</span>
              )}
            </div>
          </div>

          {/* Footer */}
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-zinc-800/80 pt-2 text-[11px]">
            <div className="flex items-center gap-1">
              <button
                type="button"
                disabled={!src.sample_video_exists}
                onClick={() => actions.onPreviewOriginalSource(src)}
                title={
                  src.sample_video_exists
                    ? `Xem video gốc (${src.sample_video_filename})`
                    : "Không có file video gốc trên máy"
                }
                className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
              >
                <Play className="h-3 w-3 fill-current" />
                Video gốc
              </button>
              {src.source_reels_url && (
                <button
                  type="button"
                  onClick={() =>
                    void openUrlInAppBrowser(src.source_reels_url!, `Reels gốc — ${src.title}`)
                  }
                  className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-zinc-300 hover:bg-zinc-800"
                  title="Mở link Reels gốc trong ứng dụng"
                >
                  <ExternalLink className="h-3 w-3" />
                  Reels
                </button>
              )}
            </div>

            <div className="flex items-center gap-1">
              <button
                type="button"
                disabled={isStatusPending}
                onClick={() =>
                  actions.onQuickSourceStatus(src.id, isUsed ? "waiting_video" : "used")
                }
                className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 font-medium transition ${
                  isUsed
                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                    : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                }`}
              >
                {isUsed ? <RotateCcw className="h-3 w-3" /> : <Check className="h-3 w-3" />}
                {isUsed ? "Chờ video" : "Đã dùng"}
              </button>
              <button
                type="button"
                onClick={() => actions.onEditSource(src)}
                title="Sửa gói nguồn"
                className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white"
              >
                <Pencil className="h-3 w-3" />
              </button>
              {sortBy === "order_asc" && (
                <div className="inline-flex items-center gap-0.5">
                  <button
                    type="button"
                    disabled={isFirstGlobal || isMovePending}
                    onClick={() => actions.onMoveOrder("source", src.id, "up")}
                    title="Đưa lên trước"
                    className="rounded border border-zinc-800 bg-zinc-900 p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-30"
                  >
                    <ArrowUp className="h-3 w-3" />
                  </button>
                  <button
                    type="button"
                    disabled={isLastGlobal || isMovePending}
                    onClick={() => actions.onMoveOrder("source", src.id, "down")}
                    title="Đưa xuống sau"
                    className="rounded border border-zinc-800 bg-zinc-900 p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-30"
                  >
                    <ArrowDown className="h-3 w-3" />
                  </button>
                </div>
              )}
              <button
                type="button"
                onClick={() => actions.onRequestDeleteSource(src)}
                title="Xóa sạch"
                className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/25"
              >
                <Trash2 className="h-3 w-3" />
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // Rendered ContentItem
  const item = entry.item;
  if (!item) return null;

  const st = ITEM_STATUS_META[item.status];
  const og = ORIGIN_META[item.origin_mode];
  const thumbSrc = item.thumbnail_url ? `${backendBaseUrl}${item.thumbnail_url}` : null;
  const isUsed = item.status === "used";

  return (
    <div
      className={`group flex flex-col overflow-hidden rounded-xl border bg-zinc-900/60 transition sm:flex-row ${
        selected
          ? "border-indigo-500 ring-1 ring-indigo-500/60"
          : "border-zinc-800 hover:border-zinc-700"
      }`}
    >
      {/* Left: Video Thumbnail */}
      <div className="relative w-full shrink-0 bg-zinc-950 sm:w-36">
        <button
          type="button"
          aria-label="Chọn mục này"
          onClick={(e) => {
            e.stopPropagation();
            actions.onToggleSelect(entry.key, e.shiftKey);
          }}
          className="absolute left-1.5 top-1.5 z-20 flex h-5 w-5 cursor-pointer items-center justify-center rounded bg-black/70 hover:bg-black"
        >
          <input
            type="checkbox"
            checked={selected}
            readOnly
            tabIndex={-1}
            className="pointer-events-none h-3.5 w-3.5 rounded border-zinc-500 bg-zinc-900 accent-indigo-600"
          />
        </button>
        <span className="pointer-events-none absolute left-8 top-1.5 z-20 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[10px] font-bold text-zinc-100">
          #{seqNumber}
        </span>

        <button
          type="button"
          onClick={() => actions.onPreviewRendered(item)}
          className="group/thumb relative block aspect-[9/14] h-full w-full overflow-hidden bg-zinc-950 text-left focus:outline-none"
        >
          {thumbSrc && item.video_exists ? (
            <img
              src={thumbSrc}
              alt={item.title}
              loading="lazy"
              decoding="async"
              className="h-full w-full object-cover transition-transform duration-300 ease-out group-hover/thumb:scale-105"
            />
          ) : (
            <div className="flex h-full min-h-[160px] w-full flex-col items-center justify-center gap-1.5 p-2 text-center text-zinc-500">
              {item.video_exists ? (
                <Film className="h-7 w-7 text-zinc-600" />
              ) : (
                <>
                  <AlertTriangle className="h-6 w-6 text-amber-500/80" />
                  <span className="text-[10px] text-amber-300">Thiếu file</span>
                </>
              )}
            </div>
          )}

          <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/80 via-transparent to-black/25" />
          {item.video_exists && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition-opacity duration-200 group-hover/thumb:opacity-100">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-indigo-600/90 text-white shadow-lg">
                <Play className="ml-0.5 h-4 w-4 fill-current" />
              </div>
            </div>
          )}

          {item.video_width && item.video_height && (
            <span className="pointer-events-none absolute right-1.5 top-1.5 rounded bg-black/75 px-1 py-0.5 text-[9px] font-medium text-zinc-200">
              {item.video_width}×{item.video_height}
            </span>
          )}

          <div className="pointer-events-none absolute inset-x-1.5 bottom-1.5 flex items-center justify-between text-[10px] font-medium text-zinc-200">
            <span className="rounded bg-black/75 px-1 py-0.5">
              {item.video_duration_seconds !== null
                ? formatDuration(item.video_duration_seconds)
                : "Video"}
            </span>
            <span className="rounded bg-black/75 px-1 py-0.5">
              {formatFileSize(item.video_size_bytes)}
            </span>
          </div>
        </button>
      </div>

      {/* Right: Details */}
      <div className="flex min-w-0 flex-1 flex-col justify-between p-3">
        <div className="space-y-2">
          <div>
            <div className="flex flex-wrap items-center gap-1">
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${st.badgeClass}`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${st.dotClass}`} />
                {st.label}
              </span>
              <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${og.badgeClass}`}>
                {og.label}
              </span>
              {item.project_name && (
                <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[10px] font-medium text-zinc-200">
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ backgroundColor: item.project_color || "#6366F1" }}
                  />
                  {item.project_name}
                </span>
              )}
              {item.preset_name && (
                <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/35 bg-indigo-500/10 px-1.5 py-0.5 text-[10px] text-indigo-300">
                  <Sparkles className="h-2.5 w-2.5" />
                  {item.preset_name}
                </span>
              )}
              {item.total_chapters !== null && (
                <span className="inline-flex items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] text-violet-300">
                  <BookOpen className="h-2.5 w-2.5" />
                  {item.total_chapters} ch
                </span>
              )}
              {item.owner_page_name && (
                <span className="rounded-full border border-sky-500/35 bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                  Page: {item.owner_page_name} ({item.posted_count}x)
                </span>
              )}
              {item.status === "queued" && item.active_campaign_name && (
                <span className="rounded-full border border-violet-500/40 bg-violet-500/15 px-1.5 py-0.5 text-[10px] text-violet-200">
                  CD: {item.active_campaign_name}
                </span>
              )}
            </div>

            <div className="mt-1.5 flex items-baseline justify-between gap-2">
              <h3
                className="truncate font-mono text-sm font-semibold text-white"
                title={item.title}
              >
                {item.title}
              </h3>
              <span className="shrink-0 text-[10px] text-zinc-500">
                {new Date(item.created_at).toLocaleDateString("vi-VN")}
              </span>
            </div>
          </div>

          {/* Compact Caption */}
          <div className="flex items-start justify-between gap-2 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5">
            {item.caption ? (
              <p className="line-clamp-2 min-w-0 flex-1 whitespace-pre-wrap break-words text-[11px] leading-relaxed text-zinc-300">
                {item.caption}
              </p>
            ) : (
              <p className="flex-1 text-[11px] italic text-zinc-500">Chưa có caption</p>
            )}
            {item.caption && (
              <button
                type="button"
                onClick={() => actions.onCopy(item.caption, `cap-${item.id}`, "Caption")}
                title="Copy Caption"
                className="shrink-0 rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                {copiedKey === `cap-${item.id}` ? (
                  <Check className="h-3 w-3 text-emerald-400" />
                ) : (
                  <Copy className="h-3 w-3" />
                )}
              </button>
            )}
          </div>

          {/* Compact Link Chương 1 */}
          <div className="flex items-center justify-between gap-1.5 rounded-lg border border-zinc-800/80 bg-zinc-950/60 px-2.5 py-1.5 text-[11px]">
            <Link2 className="h-3 w-3 shrink-0 text-sky-400" />
            {item.first_chapter_url ? (
              <>
                <button
                  type="button"
                  onClick={() =>
                    void openUrlInAppBrowser(item.first_chapter_url, `Chương 1 — ${item.title}`)
                  }
                  title={item.first_chapter_url}
                  className="min-w-0 flex-1 truncate text-left text-sky-300 hover:text-sky-200 hover:underline"
                >
                  {item.first_chapter_url}
                </button>
                <button
                  type="button"
                  onClick={() =>
                    actions.onCopy(item.first_chapter_url, `url-${item.id}`, "Link Chương 1")
                  }
                  title="Copy Link Chương 1"
                  className="shrink-0 rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                >
                  {copiedKey === `url-${item.id}` ? (
                    <Check className="h-3 w-3 text-emerald-400" />
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                </button>
              </>
            ) : (
              <span className="flex-1 italic text-zinc-500">Chưa có Link Chương 1</span>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-zinc-800/80 pt-2 text-[11px]">
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={!item.original_video_exists}
              onClick={() => actions.onPreviewOriginalItem(item)}
              title={
                item.original_video_exists
                  ? `Xem video gốc (${item.original_video_filename})`
                  : "Chưa có video gốc trên máy"
              }
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
            >
              <Play className="h-3 w-3 fill-current" />
              Video gốc
            </button>
            {item.source_reels_url && (
              <button
                type="button"
                onClick={() =>
                  void openUrlInAppBrowser(item.source_reels_url!, `Reels gốc — ${item.title}`)
                }
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-zinc-300 hover:bg-zinc-800"
                title="Mở link Reels gốc trong ứng dụng"
              >
                <ExternalLink className="h-3 w-3" />
                Reels
              </button>
            )}
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={isStatusPending}
              onClick={() => actions.onQuickItemStatus(item.id, isUsed ? "ready" : "used")}
              className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 font-medium transition ${
                isUsed
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                  : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
              }`}
            >
              {isUsed ? <RotateCcw className="h-3 w-3" /> : <Check className="h-3 w-3" />}
              {isUsed ? "Sẵn sàng" : "Đã dùng"}
            </button>
            {item.video_path && (
              <button
                type="button"
                onClick={() => actions.onCopy(item.video_path, `vpath-${item.id}`, "đường dẫn video")}
                title={`Copy đường dẫn: ${item.video_path}`}
                className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                {copiedKey === `vpath-${item.id}` ? (
                  <Check className="h-3 w-3 text-emerald-400" />
                ) : (
                  <Copy className="h-3 w-3" />
                )}
              </button>
            )}
            {window.desktopApi && item.video_exists && (
              <button
                type="button"
                onClick={() => void window.desktopApi?.revealInExplorer(item.video_path)}
                title="Mở thư mục chứa file"
                className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              >
                <FolderOpen className="h-3 w-3" />
              </button>
            )}
            <button
              type="button"
              onClick={() => actions.onEditItem(item)}
              title="Chỉnh sửa chi tiết"
              className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white"
            >
              <Pencil className="h-3 w-3" />
            </button>
            {sortBy === "order_asc" && (
              <div className="inline-flex items-center gap-0.5">
                <button
                  type="button"
                  disabled={isFirstGlobal || isMovePending}
                  onClick={() => actions.onMoveOrder("item", item.id, "up")}
                  title="Đưa lên trước"
                  className="rounded border border-zinc-800 bg-zinc-900 p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-30"
                >
                  <ArrowUp className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  disabled={isLastGlobal || isMovePending}
                  onClick={() => actions.onMoveOrder("item", item.id, "down")}
                  title="Đưa xuống sau"
                  className="rounded border border-zinc-800 bg-zinc-900 p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-30"
                >
                  <ArrowDown className="h-3 w-3" />
                </button>
              </div>
            )}
            <button
              type="button"
              onClick={() => actions.onRequestDeleteItem(item)}
              title="Xóa sạch"
              className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/25"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
});
