import {
  Archive,
  Check,
  CheckCircle2,
  Copy,
  FileSpreadsheet,
  FolderDown,
  FolderKanban,
  Trash2,
} from "lucide-react";
import type { ContentProject, ContentStatus } from "../types";

interface ContentBulkBarProps {
  selectedCount: number;
  pageEntriesCount: number;
  allPageSelected: boolean;
  selectedItemIdsCount: number;
  projects: ContentProject[];
  bulkProjectTarget: string;
  copiedKey: string | null;
  exportingExcel: boolean;
  isAssigningProject: boolean;
  isUpdatingStatus: boolean;
  onToggleSelectPage: () => void;
  onClearSelection: () => void;
  onBulkProjectTargetChange: (value: string) => void;
  onApplyBulkProject: () => void;
  onExportExcelSelected: () => void;
  onOpenBundleSelected: () => void;
  onCopyVideoPaths: () => void;
  onBulkStatus: (status: ContentStatus) => void;
  onRequestDelete: () => void;
}

export function ContentBulkBar({
  selectedCount,
  pageEntriesCount,
  allPageSelected,
  selectedItemIdsCount,
  projects,
  bulkProjectTarget,
  copiedKey,
  exportingExcel,
  isAssigningProject,
  isUpdatingStatus,
  onToggleSelectPage,
  onClearSelection,
  onBulkProjectTargetChange,
  onApplyBulkProject,
  onExportExcelSelected,
  onOpenBundleSelected,
  onCopyVideoPaths,
  onBulkStatus,
  onRequestDelete,
}: ContentBulkBarProps) {
  if (selectedCount === 0) return null;

  return (
    <div className="sticky top-2 z-30 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-500/50 bg-zinc-950/95 px-4 py-2.5 text-xs shadow-lg shadow-black/40 backdrop-blur-md">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex cursor-pointer items-center gap-2 font-medium text-indigo-200">
          <input
            type="checkbox"
            checked={allPageSelected && pageEntriesCount > 0}
            onChange={onToggleSelectPage}
            className="h-3.5 w-3.5 rounded border-indigo-400 bg-zinc-950 accent-indigo-600"
          />
          Đã chọn <strong className="text-white">{selectedCount}</strong> mục
          <span className="text-[10px] text-indigo-300/75">(Shift+Click chọn theo dải)</span>
        </label>
        <button
          type="button"
          onClick={onClearSelection}
          className="text-zinc-400 hover:text-white"
        >
          Bỏ chọn
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {/* Bulk Assign Project */}
        <div className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-zinc-900 px-2 py-1">
          <FolderKanban className="h-3.5 w-3.5 text-indigo-400" />
          <select
            value={bulkProjectTarget}
            onChange={(e) => onBulkProjectTargetChange(e.target.value)}
            className="max-w-[130px] bg-transparent text-xs text-zinc-200 focus:outline-none"
          >
            <option value="" className="bg-zinc-900">
              Bỏ khỏi dự án
            </option>
            {projects.map((p) => (
              <option key={p.id} value={String(p.id)} className="bg-zinc-900">
                {p.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={isAssigningProject}
            onClick={onApplyBulkProject}
            className="rounded bg-indigo-600 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            Gán
          </button>
        </div>

        <button
          type="button"
          disabled={exportingExcel}
          onClick={onExportExcelSelected}
          className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-emerald-200 hover:bg-emerald-500/25"
        >
          <FileSpreadsheet className="h-3.5 w-3.5" />
          Excel ({selectedCount})
        </button>
        <button
          type="button"
          onClick={onOpenBundleSelected}
          className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-sky-200 hover:bg-sky-500/25"
        >
          <FolderDown className="h-3.5 w-3.5" />
          Trọn gói
        </button>

        {selectedItemIdsCount > 0 && (
          <>
            <button
              type="button"
              onClick={onCopyVideoPaths}
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1.5 text-indigo-200 hover:bg-indigo-500/25"
            >
              {copiedKey === "bulk-vpaths" ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              Copy path
            </button>
            <button
              type="button"
              disabled={isUpdatingStatus}
              onClick={() => onBulkStatus("ready")}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-emerald-200 hover:bg-emerald-500/25"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              Sẵn sàng
            </button>
            <button
              type="button"
              disabled={isUpdatingStatus}
              onClick={() => onBulkStatus("used")}
              className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-sky-200 hover:bg-sky-500/25"
            >
              <Check className="h-3.5 w-3.5" />
              Đã dùng
            </button>
            <button
              type="button"
              disabled={isUpdatingStatus}
              onClick={() => onBulkStatus("archived")}
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-zinc-200 hover:bg-zinc-700"
            >
              <Archive className="h-3.5 w-3.5" />
              Lưu trữ
            </button>
          </>
        )}

        <button
          type="button"
          onClick={onRequestDelete}
          className="inline-flex items-center gap-1 rounded-lg border border-rose-500/50 bg-rose-600/20 px-2.5 py-1.5 font-medium text-rose-200 hover:bg-rose-600/35"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Xóa sạch ({selectedCount})
        </button>
      </div>
    </div>
  );
}
