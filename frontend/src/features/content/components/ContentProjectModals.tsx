import { FolderKanban, Save, Trash2, X } from "lucide-react";
import { PROJECT_COLOR_PALETTE } from "../constants";
import type { ContentProject } from "../types";

interface ContentProjectEditModalProps {
  mode: "create" | "edit";
  name: string;
  description: string;
  color: string;
  isPending: boolean;
  onNameChange: (val: string) => void;
  onDescriptionChange: (val: string) => void;
  onColorChange: (val: string) => void;
  onSave: () => void;
  onClose: () => void;
}

export function ContentProjectEditModal({
  mode,
  name,
  description,
  color,
  isPending,
  onNameChange,
  onDescriptionChange,
  onColorChange,
  onSave,
  onClose,
}: ContentProjectEditModalProps) {
  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
          <h3 className="flex items-center gap-2 text-base font-semibold text-white">
            <FolderKanban className="h-4 w-4 text-indigo-400" />
            {mode === "create" ? "Tạo Dự án Content mới" : "Chỉnh sửa Dự án"}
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
          <label className="block space-y-1">
            <span className="text-zinc-300">Tên dự án *</span>
            <input
              type="text"
              value={name}
              onChange={(e) => onNameChange(e.target.value)}
              placeholder="VD: Kênh Truyện US Tháng 12"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-zinc-300">Mô tả (tùy chọn)</span>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => onDescriptionChange(e.target.value)}
              placeholder="Ghi chú nguồn truyện, nhóm page..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <div className="space-y-1.5">
            <span className="text-zinc-300">Màu nhận diện</span>
            <div className="flex flex-wrap gap-2">
              {PROJECT_COLOR_PALETTE.map((col) => (
                <button
                  key={col}
                  type="button"
                  onClick={() => onColorChange(col)}
                  className={`h-7 w-7 rounded-full border-2 transition ${
                    color === col
                      ? "scale-110 border-white"
                      : "border-transparent opacity-80 hover:opacity-100"
                  }`}
                  style={{ backgroundColor: col }}
                />
              ))}
            </div>
          </div>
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
            disabled={!name.trim() || isPending}
            onClick={onSave}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {isPending ? "Đang lưu..." : "Lưu Dự án"}
          </button>
        </div>
      </div>
    </div>
  );
}

interface ContentProjectDeleteModalProps {
  project: ContentProject;
  deleteContents: boolean;
  deleteVideoFiles: boolean;
  isPending: boolean;
  onDeleteContentsChange: (val: boolean) => void;
  onDeleteVideoFilesChange: (val: boolean) => void;
  onConfirm: () => void;
  onClose: () => void;
}

export function ContentProjectDeleteModal({
  project,
  deleteContents,
  deleteVideoFiles,
  isPending,
  onDeleteContentsChange,
  onDeleteVideoFilesChange,
  onConfirm,
  onClose,
}: ContentProjectDeleteModalProps) {
  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
      >
        <h3 className="text-base font-semibold text-white">
          Xóa Dự án &ldquo;{project.name}&rdquo;?
        </h3>
        <p className="mt-1.5 text-xs text-zinc-400">
          Mặc định chỉ xóa vỏ dự án — các Content bên trong ({project.total_count} mục) sẽ được giữ nguyên và chuyển về mục <strong>Chưa phân loại</strong>.
        </p>

        <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
          <input
            type="checkbox"
            checked={deleteContents}
            onChange={(e) => {
              onDeleteContentsChange(e.target.checked);
              if (!e.target.checked) onDeleteVideoFilesChange(false);
            }}
            className="mt-0.5 h-3.5 w-3.5 rounded border-rose-400 bg-zinc-950 accent-rose-600"
          />
          <span>
            <strong>Xóa kèm toàn bộ Content thuộc dự án này</strong> ({project.total_count} mục).
          </span>
        </label>

        {deleteContents && (
          <label className="mt-2.5 flex cursor-pointer items-start gap-2.5 rounded-xl border border-rose-500/45 bg-rose-500/15 p-3 text-xs text-rose-100">
            <input
              type="checkbox"
              checked={deleteVideoFiles}
              onChange={(e) => onDeleteVideoFilesChange(e.target.checked)}
              className="mt-0.5 h-3.5 w-3.5 rounded border-rose-400 bg-zinc-950 accent-rose-600"
            />
            <span>
              <strong>Xóa sạch luôn file video + video gốc + thumbnail trên ổ cứng</strong> (nếu không còn mục nào khác dùng chung).
            </span>
          </label>
        )}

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
            onClick={onConfirm}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" />
            {isPending ? "Đang xóa..." : "Xác nhận xóa"}
          </button>
        </div>
      </div>
    </div>
  );
}
