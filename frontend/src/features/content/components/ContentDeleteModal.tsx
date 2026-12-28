import { AlertTriangle, Loader2, Trash2 } from "lucide-react";
import type { ContentItem, ContentSource } from "../types";

export interface ContentDeleteDialogState {
  mode: "single_item" | "bulk_mixed" | "single_source";
  item?: ContentItem;
  source?: ContentSource;
  itemIds: number[];
  sourceIds: number[];
  hasQueuedItems?: boolean;
}

interface ContentDeleteModalProps {
  dialog: ContentDeleteDialogState;
  cleanAll: boolean;
  isPending: boolean;
  onChangeCleanAll: (value: boolean) => void;
  onConfirm: () => void;
  onClose: () => void;
}

export function ContentDeleteModal({
  dialog,
  cleanAll,
  isPending,
  onChangeCleanAll,
  onConfirm,
  onClose,
}: ContentDeleteModalProps) {
  const totalCount = dialog.itemIds.length + dialog.sourceIds.length;
  const title =
    dialog.mode === "single_item"
      ? `Xóa Content '${dialog.item?.title}'?`
      : dialog.mode === "single_source"
        ? `Xóa gói chờ video '${dialog.source?.title}'?`
        : `Xóa ${totalCount} mục Content đã chọn?`;

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
      >
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-rose-500/35 bg-rose-500/15 text-rose-400">
            <Trash2 className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h3 className="text-base font-semibold text-white">{title}</h3>
            <p className="mt-1 text-xs text-zinc-400">
              Thao tác này không thể hoàn tác. Hãy kiểm tra tùy chọn dọn dẹp bên dưới trước khi xác nhận.
            </p>
          </div>
        </div>

        {dialog.hasQueuedItems && (
          <div className="mt-3.5 flex items-start gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>
              Có mục đang ở trạng thái <strong>Đang chờ đăng</strong>. Nếu tiếp tục xóa, bài chờ đăng đó sẽ tự động được bỏ qua khỏi hàng chờ chiến dịch.
            </span>
          </div>
        )}

        <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-100">
          <input
            type="checkbox"
            checked={cleanAll}
            onChange={(e) => onChangeCleanAll(e.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-rose-400 bg-zinc-950 accent-rose-600"
          />
          <span className="space-y-1">
            <strong className="block text-rose-200">Xóa sạch hoàn toàn (Khuyên dùng)</strong>
            <span className="block text-[11px] leading-relaxed text-rose-200/80">
              Xóa bản ghi Kho Content, xóa file video đã render + video gốc không còn dùng chung + ảnh thumbnail cache, và dọn luôn gói nguồn trống (không bị biến lại thành thẻ &ldquo;Chưa có video&rdquo;).
            </span>
          </span>
        </label>

        {!cleanAll && (
          <p className="mt-2 text-[11px] text-zinc-500">
            Đang chọn: chỉ xóa bản ghi trong Kho Content, giữ nguyên file video trên ổ cứng.
          </p>
        )}

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={isPending}
            onClick={onClose}
            className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
          >
            Huỷ
          </button>
          <button
            type="button"
            disabled={isPending}
            onClick={onConfirm}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-60"
          >
            {isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Trash2 className="h-3.5 w-3.5" />
            )}
            {isPending
              ? "Đang xóa..."
              : cleanAll
                ? "Xóa sạch ngay"
                : "Xóa bản ghi"}
          </button>
        </div>
      </div>
    </div>
  );
}
