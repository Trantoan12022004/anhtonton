import { FolderDown, FolderOpen, Loader2, X } from "lucide-react";

interface ContentBundleExportModalProps {
  scope: "selected" | "filtered";
  selectedCount: number;
  filteredCount: number;
  targetDir: string;
  excelName: string;
  prefixSeq: boolean;
  isPending: boolean;
  onTargetDirChange: (val: string) => void;
  onExcelNameChange: (val: string) => void;
  onPrefixSeqChange: (val: boolean) => void;
  onConfirm: () => void;
  onClose: () => void;
}

export function ContentBundleExportModal({
  scope,
  selectedCount,
  filteredCount,
  targetDir,
  excelName,
  prefixSeq,
  isPending,
  onTargetDirChange,
  onExcelNameChange,
  onPrefixSeqChange,
  onConfirm,
  onClose,
}: ContentBundleExportModalProps) {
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
          <h3 className="flex items-center gap-2 text-base font-semibold text-white">
            <FolderDown className="h-4 w-4 text-sky-400" />
            Xuất trọn gói Video + Excel vào thư mục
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
          <p className="text-zinc-400">
            Sao chép toàn bộ video{" "}
            <strong>
              {scope === "selected"
                ? `(${selectedCount} mục đã chọn)`
                : `(${filteredCount} mục phù hợp bộ lọc)`}
            </strong>{" "}
            cùng 1 file Excel (`.xlsx`) chứa Caption + Link Chương 1 đồng nhất 1-1 theo đúng thứ tự hiện tại.
          </p>

          <div className="space-y-1">
            <span className="text-zinc-300">Thư mục đích *</span>
            <div className="flex gap-2">
              <input
                type="text"
                value={targetDir}
                onChange={(e) => onTargetDirChange(e.target.value)}
                placeholder="VD: D:\Exports\DuAn_Thang12"
                className="flex-1 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-white focus:border-sky-500 focus:outline-none"
              />
              {window.desktopApi?.selectDirectory && (
                <button
                  type="button"
                  onClick={async () => {
                    const picked = await window.desktopApi?.selectDirectory();
                    if (picked) onTargetDirChange(picked);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-zinc-200 hover:bg-zinc-800"
                >
                  <FolderOpen className="h-4 w-4" />
                  Chọn
                </button>
              )}
            </div>
          </div>

          <label className="block space-y-1">
            <span className="text-zinc-300">Tên file Excel (tùy chọn)</span>
            <input
              type="text"
              value={excelName}
              onChange={(e) => onExcelNameChange(e.target.value)}
              placeholder="Để trống tự đặt: content_export_YYYYMMDD.xlsx"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-sky-500 focus:outline-none"
            />
          </label>

          <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-sky-500/30 bg-sky-500/10 p-3 text-sky-100">
            <input
              type="checkbox"
              checked={prefixSeq}
              onChange={(e) => onPrefixSeqChange(e.target.checked)}
              className="mt-0.5 h-3.5 w-3.5 rounded border-sky-400 bg-zinc-950 accent-sky-600"
            />
            <span>
              <strong>Đánh số thứ tự đầu tên file video (`001_...`, `002_...`)</strong> để khớp tuyệt đối 1-1 với cột STT &amp; Tên file trong Excel khi mở thư mục.
            </span>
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
            disabled={!targetDir.trim() || isPending}
            onClick={onConfirm}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <FolderDown className="h-3.5 w-3.5" />
            )}
            {isPending ? "Đang xuất trọn gói..." : "Xuất trọn gói ngay"}
          </button>
        </div>
      </div>
    </div>
  );
}
