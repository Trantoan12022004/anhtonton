import { memo } from "react";
import {
  ArrowDown,
  ArrowUp,
  Check,
  Copy,
  Film,
  FolderOpen,
  FolderPlus,
  Pencil,
  Play,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { formatDuration, formatFileSize } from "../../../shared/components/media";
import { openUrlInAppBrowser } from "../api";
import { ORIGIN_META } from "../constants";
import type { ContentSortBy, ContentStatus, UnifiedContentEntryOut } from "../types";
import type { ContentEntryActions } from "./ContentCard";

interface ContentTableViewProps {
  entries: UnifiedContentEntryOut[];
  pageOffset: number;
  totalFiltered: number;
  selectedKeySet: Set<string>;
  allPageSelected: boolean;
  sortBy: ContentSortBy;
  backendBaseUrl: string;
  copiedKey: string | null;
  isStatusPending: boolean;
  isMovePending: boolean;
  onToggleSelectPage: () => void;
  actions: ContentEntryActions;
}

export const ContentTableView = memo(function ContentTableView({
  entries,
  pageOffset,
  totalFiltered,
  selectedKeySet,
  allPageSelected,
  sortBy,
  backendBaseUrl,
  copiedKey,
  isStatusPending,
  isMovePending,
  onToggleSelectPage,
  actions,
}: ContentTableViewProps) {
  return (
    <div className="max-h-[72vh] overflow-auto rounded-2xl border border-zinc-800 bg-zinc-900/50">
      <table className="w-full min-w-[1040px] border-collapse text-left text-xs">
        <thead className="sticky top-0 z-10 bg-zinc-950/95 backdrop-blur-sm">
          <tr className="border-b border-zinc-800 text-[11px] uppercase tracking-wider text-zinc-500">
            <th className="w-16 px-3 py-2.5">
              <div className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={allPageSelected && entries.length > 0}
                  onChange={onToggleSelectPage}
                  className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 accent-indigo-600"
                />
                <span>#</span>
              </div>
            </th>
            <th className="w-24 px-3 py-2.5">Video</th>
            <th className="w-28 px-3 py-2.5">Video gốc</th>
            <th className="px-3 py-2.5">Tên / Dự án / Nguồn</th>
            <th className="w-[24%] px-3 py-2.5">Caption</th>
            <th className="w-[18%] px-3 py-2.5">Link Chương 1</th>
            <th className="w-36 px-3 py-2.5">Trạng thái</th>
            <th className="w-36 px-3 py-2.5 text-right">Thao tác</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-800/80">
          {entries.map((entry, idx) => {
            const seqNumber = pageOffset + idx + 1;
            const isFirstGlobal = seqNumber === 1;
            const isLastGlobal = seqNumber >= totalFiltered;
            const entrySelected = selectedKeySet.has(entry.key);

            if (entry.kind === "waiting_source" && entry.source) {
              const src = entry.source;
              const og = ORIGIN_META[src.origin_mode];
              const isUsed = src.status === "used";
              return (
                <tr
                  key={entry.key}
                  className={
                    entrySelected ? "bg-indigo-500/10" : "bg-amber-950/10 hover:bg-zinc-900/80"
                  }
                >
                  <td className="px-3 py-2 align-top">
                    <div className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={entrySelected}
                        onClick={(e) => {
                          e.stopPropagation();
                          actions.onToggleSelect(entry.key, e.shiftKey);
                        }}
                        onChange={() => undefined}
                        className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 accent-indigo-600"
                      />
                      <span className="font-mono text-[11px] font-semibold text-zinc-400">
                        {seqNumber}
                      </span>
                    </div>
                    {sortBy === "order_asc" && (
                      <div className="mt-1 flex items-center gap-0.5">
                        <button
                          type="button"
                          disabled={isFirstGlobal || isMovePending}
                          onClick={() => actions.onMoveOrder("source", src.id, "up")}
                          className="rounded border border-zinc-800 bg-zinc-900 p-0.5 text-zinc-400 hover:text-white disabled:opacity-30"
                        >
                          <ArrowUp className="h-2.5 w-2.5" />
                        </button>
                        <button
                          type="button"
                          disabled={isLastGlobal || isMovePending}
                          onClick={() => actions.onMoveOrder("source", src.id, "down")}
                          className="rounded border border-zinc-800 bg-zinc-900 p-0.5 text-zinc-400 hover:text-white disabled:opacity-30"
                        >
                          <ArrowDown className="h-2.5 w-2.5" />
                        </button>
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 align-top">
                    <button
                      type="button"
                      onClick={() => actions.onQuickPickAttach(src)}
                      className="inline-flex w-full items-center justify-center gap-1 rounded bg-amber-600 px-2 py-1.5 text-[10px] font-semibold text-white hover:bg-amber-500"
                    >
                      <FolderPlus className="h-3 w-3" />
                      Gắn video
                    </button>
                  </td>
                  <td className="px-3 py-2 align-top">
                    <button
                      type="button"
                      disabled={!src.sample_video_exists}
                      onClick={() => actions.onPreviewOriginalSource(src)}
                      className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
                    >
                      <Play className="h-3 w-3 fill-current" />
                      Gốc
                    </button>
                  </td>
                  <td className="px-3 py-2 align-top">
                    <div className="font-medium text-white">{src.title}</div>
                    <div className="mt-1 flex flex-wrap items-center gap-1">
                      <span className={`rounded-full border px-1.5 py-0.5 text-[10px] ${og.badgeClass}`}>
                        {og.label}
                      </span>
                      {src.project_name && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 text-[10px] text-zinc-200">
                          <span
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ backgroundColor: src.project_color || "#6366F1" }}
                          />
                          {src.project_name}
                        </span>
                      )}
                      {src.total_chapters !== null && (
                        <span className="rounded-full border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] text-violet-300">
                          {src.total_chapters} ch
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2 align-top">
                    {src.caption ? (
                      <p className="line-clamp-2 whitespace-pre-wrap break-words text-zinc-300">
                        {src.caption}
                      </p>
                    ) : (
                      <span className="italic text-zinc-600">Trống</span>
                    )}
                  </td>
                  <td className="px-3 py-2 align-top">
                    {src.first_chapter_url ? (
                      <button
                        type="button"
                        onClick={() =>
                          void openUrlInAppBrowser(src.first_chapter_url, `Chương 1 — ${src.title}`)
                        }
                        className="block max-w-[180px] truncate text-left text-sky-300 underline decoration-sky-500/40 hover:text-sky-200"
                      >
                        {src.first_chapter_url}
                      </button>
                    ) : (
                      <span className="italic text-zinc-600">Trống</span>
                    )}
                  </td>
                  <td className="px-3 py-2 align-top">
                    <button
                      type="button"
                      disabled={isStatusPending}
                      onClick={() =>
                        actions.onQuickSourceStatus(src.id, isUsed ? "waiting_video" : "used")
                      }
                      className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium ${
                        isUsed
                          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                          : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                      }`}
                    >
                      {isUsed ? <RotateCcw className="h-3 w-3" /> : <Check className="h-3 w-3" />}
                      {isUsed ? "Chờ video" : "Đã dùng"}
                    </button>
                  </td>
                  <td className="px-3 py-2 text-right align-top">
                    <div className="inline-flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => actions.onEditSource(src)}
                        title="Sửa"
                        className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => actions.onRequestDeleteSource(src)}
                        title="Xóa sạch"
                        className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            }

            const item = entry.item;
            if (!item) return null;
            const og = ORIGIN_META[item.origin_mode];
            const thumbSrc = item.thumbnail_url ? `${backendBaseUrl}${item.thumbnail_url}` : null;
            const isUsed = item.status === "used";

            return (
              <tr
                key={entry.key}
                className={`transition ${entrySelected ? "bg-indigo-500/10" : "hover:bg-zinc-900/80"}`}
              >
                <td className="px-3 py-2 align-top">
                  <div className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={entrySelected}
                      onClick={(e) => {
                        e.stopPropagation();
                        actions.onToggleSelect(entry.key, e.shiftKey);
                      }}
                      onChange={() => undefined}
                      className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 accent-indigo-600"
                    />
                    <span className="font-mono text-[11px] font-semibold text-zinc-400">
                      {seqNumber}
                    </span>
                  </div>
                  {sortBy === "order_asc" && (
                    <div className="mt-1 flex items-center gap-0.5">
                      <button
                        type="button"
                        disabled={isFirstGlobal || isMovePending}
                        onClick={() => actions.onMoveOrder("item", item.id, "up")}
                        className="rounded border border-zinc-800 bg-zinc-900 p-0.5 text-zinc-400 hover:text-white disabled:opacity-30"
                      >
                        <ArrowUp className="h-2.5 w-2.5" />
                      </button>
                      <button
                        type="button"
                        disabled={isLastGlobal || isMovePending}
                        onClick={() => actions.onMoveOrder("item", item.id, "down")}
                        className="rounded border border-zinc-800 bg-zinc-900 p-0.5 text-zinc-400 hover:text-white disabled:opacity-30"
                      >
                        <ArrowDown className="h-2.5 w-2.5" />
                      </button>
                    </div>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  <button
                    type="button"
                    onClick={() => actions.onPreviewRendered(item)}
                    className="group/t relative block h-14 w-10 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950"
                  >
                    {thumbSrc && item.video_exists ? (
                      <img
                        src={thumbSrc}
                        alt={item.title}
                        loading="lazy"
                        decoding="async"
                        className="h-full w-full object-cover transition-transform duration-200 group-hover/t:scale-110"
                      />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center text-zinc-600">
                        <Film className="h-4 w-4" />
                      </div>
                    )}
                    <div className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 transition group-hover/t:opacity-100">
                      <Play className="h-3.5 w-3.5 fill-white text-white" />
                    </div>
                  </button>
                </td>
                <td className="px-3 py-2 align-top">
                  <button
                    type="button"
                    disabled={!item.original_video_exists}
                    onClick={() => actions.onPreviewOriginalItem(item)}
                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:border-zinc-800 disabled:bg-zinc-900 disabled:text-zinc-500"
                  >
                    <Play className="h-3 w-3 fill-current" />
                    Gốc
                  </button>
                </td>
                <td className="px-3 py-2 align-top">
                  <div className="font-mono font-medium text-white">{item.title}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-1">
                    <span className={`rounded-full border px-1.5 py-0.5 text-[10px] ${og.badgeClass}`}>
                      {og.label}
                    </span>
                    {item.project_name && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 text-[10px] text-zinc-200">
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{ backgroundColor: item.project_color || "#6366F1" }}
                        />
                        {item.project_name}
                      </span>
                    )}
                    {item.preset_name && (
                      <span className="rounded-full border border-indigo-500/35 bg-indigo-500/10 px-1.5 py-0.5 text-[10px] text-indigo-300">
                        {item.preset_name}
                      </span>
                    )}
                  </div>
                  <div className="mt-1 text-[10px] text-zinc-500">
                    {item.video_duration_seconds !== null
                      ? `${formatDuration(item.video_duration_seconds)} · `
                      : ""}
                    {formatFileSize(item.video_size_bytes)} ·{" "}
                    {new Date(item.created_at).toLocaleDateString("vi-VN")}
                  </div>
                </td>
                <td className="px-3 py-2 align-top">
                  {item.caption ? (
                    <div className="space-y-1">
                      <p className="line-clamp-2 whitespace-pre-wrap break-words text-zinc-300">
                        {item.caption}
                      </p>
                      <button
                        type="button"
                        onClick={() => actions.onCopy(item.caption, `tcap-${item.id}`, "Caption")}
                        className="inline-flex items-center gap-1 text-[10px] text-zinc-400 hover:text-white"
                      >
                        <Copy className="h-2.5 w-2.5" />
                        Copy
                      </button>
                    </div>
                  ) : (
                    <span className="italic text-zinc-600">Trống</span>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  {item.first_chapter_url ? (
                    <div className="space-y-1">
                      <button
                        type="button"
                        onClick={() =>
                          void openUrlInAppBrowser(
                            item.first_chapter_url,
                            `Chương 1 — ${item.title}`,
                          )
                        }
                        className="block max-w-[180px] truncate text-left text-sky-300 underline decoration-sky-500/40 hover:text-sky-200"
                        title={item.first_chapter_url}
                      >
                        {item.first_chapter_url}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          actions.onCopy(item.first_chapter_url, `turl-${item.id}`, "Link Chương 1")
                        }
                        className="inline-flex items-center gap-1 text-[10px] text-zinc-400 hover:text-white"
                      >
                        <Copy className="h-2.5 w-2.5" />
                        Copy link
                      </button>
                    </div>
                  ) : (
                    <span className="italic text-zinc-600">Trống</span>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  <div className="flex flex-col items-start gap-1">
                    <button
                      type="button"
                      disabled={isStatusPending}
                      onClick={() => actions.onQuickItemStatus(item.id, isUsed ? "ready" : "used")}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2 py-0.5 text-[11px] font-medium ${
                        isUsed
                          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                          : "border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                      }`}
                    >
                      {isUsed ? <RotateCcw className="h-3 w-3" /> : <Check className="h-3 w-3" />}
                      {isUsed ? "Sẵn sàng" : "Đã dùng"}
                    </button>
                    <select
                      value={item.status}
                      onChange={(e) =>
                        actions.onQuickItemStatus(item.id, e.target.value as ContentStatus)
                      }
                      className="rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-[10px] text-zinc-300 focus:border-indigo-500 focus:outline-none"
                    >
                      <option value="ready">Sẵn sàng</option>
                      <option value="queued">Đang chờ đăng</option>
                      <option value="used">Đã dùng</option>
                      <option value="archived">Lưu trữ</option>
                    </select>
                  </div>
                </td>
                <td className="px-3 py-2 text-right align-top">
                  <div className="inline-flex items-center gap-1">
                    {item.video_path && (
                      <button
                        type="button"
                        onClick={() =>
                          actions.onCopy(item.video_path, `tvpath-${item.id}`, "đường dẫn video")
                        }
                        title={`Copy đường dẫn: ${item.video_path}`}
                        className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white"
                      >
                        {copiedKey === `tvpath-${item.id}` ? (
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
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
                        <FolderOpen className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => actions.onEditItem(item)}
                      title="Chỉnh sửa"
                      className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => actions.onRequestDeleteItem(item)}
                      title="Xóa sạch"
                      className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
});
