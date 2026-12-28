import { useState } from "react";
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import { CONTENT_PAGE_SIZE_OPTIONS } from "../constants";

interface ContentPaginationProps {
  page: number;
  pageSize: number;
  totalPages: number;
  totalFiltered: number;
  isFetching?: boolean;
  compact?: boolean;
  pageSizeOptions?: readonly number[];
  onPageChange: (nextPage: number) => void;
  onPageSizeChange?: (nextSize: number) => void;
}

function buildPageNumbers(current: number, total: number): Array<number | "ellipsis"> {
  if (total <= 7) {
    return Array.from({ length: total }, (_, idx) => idx + 1);
  }
  const pages: Array<number | "ellipsis"> = [1];
  const left = Math.max(2, current - 1);
  const right = Math.min(total - 1, current + 1);
  if (left > 2) pages.push("ellipsis");
  for (let p = left; p <= right; p += 1) {
    pages.push(p);
  }
  if (right < total - 1) pages.push("ellipsis");
  pages.push(total);
  return pages;
}

export function ContentPagination({
  page,
  pageSize,
  totalPages,
  totalFiltered,
  isFetching = false,
  compact = false,
  pageSizeOptions = CONTENT_PAGE_SIZE_OPTIONS,
  onPageChange,
  onPageSizeChange,
}: ContentPaginationProps) {
  const [jumpValue, setJumpValue] = useState("");

  if (totalFiltered === 0) return null;

  const startIdx = (page - 1) * pageSize + 1;
  const endIdx = Math.min(totalFiltered, page * pageSize);
  const pageButtons = buildPageNumbers(page, totalPages);

  const handleJump = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = Number.parseInt(jumpValue, 10);
    if (!Number.isFinite(parsed)) return;
    const clamped = Math.max(1, Math.min(totalPages, parsed));
    setJumpValue("");
    if (clamped !== page) {
      onPageChange(clamped);
    }
  };

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/55 ${
        compact ? "px-3 py-2 text-[11px]" : "px-4 py-2.5 text-xs"
      }`}
    >
      <div className="flex flex-wrap items-center gap-2 text-zinc-400">
        <span>
          Hiển thị{" "}
          <strong className="text-zinc-100">
            {startIdx}–{endIdx}
          </strong>{" "}
          / <strong className="text-white">{totalFiltered}</strong> mục
        </span>
        {onPageSizeChange && (
          <div className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-0.5">
            <span className="text-[11px] text-zinc-500">Mỗi trang:</span>
            <select
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="bg-transparent text-xs font-medium text-zinc-200 focus:outline-none"
            >
              {pageSizeOptions.map((opt) => (
                <option key={opt} value={opt} className="bg-zinc-900">
                  {opt}
                </option>
              ))}
            </select>
          </div>
        )}
        {isFetching && (
          <span className="text-[11px] text-indigo-300">Đang cập nhật...</span>
        )}
      </div>

      {totalPages > 1 && (
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onPageChange(1)}
            title="Trang đầu"
            className="rounded-lg border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
          >
            <ChevronsLeft className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
            title="Trang trước"
            className="rounded-lg border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>

          {pageButtons.map((entry, idx) =>
            entry === "ellipsis" ? (
              <span key={`e-${idx}`} className="px-1.5 text-zinc-500">
                …
              </span>
            ) : (
              <button
                key={entry}
                type="button"
                onClick={() => onPageChange(entry)}
                className={`min-w-[28px] rounded-lg border px-2 py-1 font-medium transition ${
                  entry === page
                    ? "border-indigo-500 bg-indigo-600 text-white"
                    : "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700 hover:text-white"
                }`}
              >
                {entry}
              </button>
            ),
          )}

          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onPageChange(page + 1)}
            title="Trang sau"
            className="rounded-lg border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onPageChange(totalPages)}
            title="Trang cuối"
            className="rounded-lg border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
          >
            <ChevronsRight className="h-3.5 w-3.5" />
          </button>

          {!compact && totalPages > 5 && (
            <form onSubmit={handleJump} className="ml-1.5 inline-flex items-center gap-1">
              <input
                type="number"
                min={1}
                max={totalPages}
                value={jumpValue}
                onChange={(e) => setJumpValue(e.target.value)}
                placeholder={`1–${totalPages}`}
                className="w-16 rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-center text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="submit"
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800"
              >
                Đi
              </button>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
