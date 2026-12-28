import {
  ArrowDownUp,
  Clapperboard,
  FileSpreadsheet,
  FolderDown,
  FolderKanban,
  FolderOpen,
  HardDrive,
  LayoutGrid,
  List,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import type { StorageUsage } from "../../system/types";
import type {
  ContentOriginMode,
  ContentProject,
  ContentSortBy,
  UnifiedContentStatusFilter,
  UnifiedContentSummary,
} from "../types";

interface ContentToolbarProps {
  storageInfo?: StorageUsage;
  summary: UnifiedContentSummary;
  projects: ContentProject[];
  presets: string[];
  batches: string[];
  statusFilter: UnifiedContentStatusFilter;
  originFilter: ContentOriginMode | "all";
  presetFilter: string;
  batchFilter: string;
  projectFilter: string;
  sortBy: ContentSortBy;
  search: string;
  viewMode: "grid" | "table";
  pageEntriesCount: number;
  allPageSelected: boolean;
  totalFiltered: number;
  exportingExcel: boolean;
  isFetching: boolean;
  hasActiveFilters: boolean;
  onStatusChange: (next: UnifiedContentStatusFilter) => void;
  onOriginChange: (next: ContentOriginMode | "all") => void;
  onPresetChange: (next: string) => void;
  onBatchChange: (next: string) => void;
  onProjectChange: (next: string) => void;
  onSortChange: (next: ContentSortBy) => void;
  onSearchChange: (next: string) => void;
  onViewModeChange: (next: "grid" | "table") => void;
  onResetFilters: () => void;
  onToggleSelectPage: () => void;
  onSelectUsedOnPage: () => void;
  onExportExcel: () => void;
  onOpenBundleExport: () => void;
  onRefresh: () => void;
  onOpenCreate: () => void;
  onOpenStorageModal: () => void;
  onCreateProject: () => void;
  onEditProject: (proj: ContentProject) => void;
  onDeleteProject: (proj: ContentProject) => void;
}

export function ContentToolbar({
  storageInfo,
  summary,
  projects,
  presets,
  batches,
  statusFilter,
  originFilter,
  presetFilter,
  batchFilter,
  projectFilter,
  sortBy,
  search,
  viewMode,
  pageEntriesCount,
  allPageSelected,
  totalFiltered,
  exportingExcel,
  isFetching,
  hasActiveFilters,
  onStatusChange,
  onOriginChange,
  onPresetChange,
  onBatchChange,
  onProjectChange,
  onSortChange,
  onSearchChange,
  onViewModeChange,
  onResetFilters,
  onToggleSelectPage,
  onSelectUsedOnPage,
  onExportExcel,
  onOpenBundleExport,
  onRefresh,
  onOpenCreate,
  onOpenStorageModal,
  onCreateProject,
  onEditProject,
  onDeleteProject,
}: ContentToolbarProps) {
  return (
    <div className="space-y-3.5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-semibold tracking-tight text-white">
            <Clapperboard className="h-6 w-6 text-indigo-400" />
            Kho Content
            <span className="rounded-full border border-zinc-800 bg-zinc-900 px-2.5 py-0.5 text-xs font-medium text-zinc-300">
              {summary.total} mục
            </span>
          </h1>
          <p className="mt-1 text-xs text-zinc-400">
            Quản lý tập trung video đã biên tập, gói chờ gắn video, video gốc đối chiếu, caption và Link Chương 1.
          </p>
          {storageInfo && (
            <div className="mt-2 inline-flex max-w-full flex-wrap items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900/70 px-2.5 py-1 text-[11px] text-zinc-400">
              <HardDrive className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
              <span>Nơi lưu:</span>
              <button
                type="button"
                onClick={() => {
                  if (window.desktopApi?.openLocalFolder) {
                    void window.desktopApi.openLocalFolder(storageInfo.media_dir);
                  } else if (window.desktopApi?.revealInExplorer) {
                    void window.desktopApi.revealInExplorer(storageInfo.media_dir);
                  }
                }}
                title={`Mở thư mục: ${storageInfo.media_dir}`}
                className="max-w-[320px] truncate font-mono text-zinc-200 hover:text-emerald-300 hover:underline"
              >
                {storageInfo.media_dir}
              </button>
              <span className="text-zinc-600">•</span>
              <span className="text-zinc-500">
                Trống <strong className="text-emerald-300">{storageInfo.disk_free_gb} GB</strong>
              </span>
              <button
                type="button"
                onClick={onOpenStorageModal}
                className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-200 hover:bg-emerald-500/25"
              >
                <FolderOpen className="h-3 w-3" />
                Đổi chỗ lưu
              </button>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={exportingExcel || totalFiltered === 0}
            onClick={onExportExcel}
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-45"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" />
            {exportingExcel ? "Đang xuất..." : "Xuất Excel"}
          </button>
          <button
            type="button"
            disabled={totalFiltered === 0}
            onClick={onOpenBundleExport}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-45"
          >
            <FolderDown className="h-3.5 w-3.5" />
            Xuất trọn gói
          </button>
          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Làm mới
          </button>
          <button
            type="button"
            onClick={onOpenCreate}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            Thêm Content
          </button>
        </div>
      </div>

      {/* Compact KPI Summary Cards */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
        <SummaryCard
          label="Tổng Content"
          count={summary.total}
          sub={`${summary.option2_count} K1 · ${summary.type2_count} K2 · ${summary.option1_count} Batch`}
          active={statusFilter === "all"}
          accent="indigo"
          onClick={() => onStatusChange("all")}
        />
        <SummaryCard
          label="Sẵn sàng đăng"
          count={summary.ready_count}
          sub="Có video · Chưa dùng"
          active={statusFilter === "ready"}
          accent="emerald"
          onClick={() => onStatusChange(statusFilter === "ready" ? "all" : "ready")}
        />
        <SummaryCard
          label="Đang chờ đăng"
          count={summary.queued_count}
          sub="Trong chiến dịch"
          active={statusFilter === "queued"}
          accent="violet"
          onClick={() => onStatusChange(statusFilter === "queued" ? "all" : "queued")}
        />
        <SummaryCard
          label="Chưa có video"
          count={summary.waiting_count}
          sub="Kiểu 2 · Chờ gắn"
          active={statusFilter === "waiting_video"}
          accent="amber"
          onClick={() =>
            onStatusChange(statusFilter === "waiting_video" ? "all" : "waiting_video")
          }
        />
        <SummaryCard
          label="Đã sử dụng"
          count={summary.used_count}
          sub="Đã đăng / Đánh dấu"
          active={statusFilter === "used"}
          accent="sky"
          onClick={() => onStatusChange(statusFilter === "used" ? "all" : "used")}
        />
        <SummaryCard
          label="Lưu trữ"
          count={summary.archived_count}
          sub="Đã cất kho"
          active={statusFilter === "archived"}
          accent="zinc"
          onClick={() => onStatusChange(statusFilter === "archived" ? "all" : "archived")}
        />
      </div>

      {/* Projects Bar */}
      <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3 py-2">
        <span className="inline-flex items-center gap-1.5 pr-1 text-xs font-semibold text-zinc-400">
          <FolderKanban className="h-3.5 w-3.5 text-indigo-400" />
          Dự án:
        </span>
        <button
          type="button"
          onClick={() => onProjectChange("all")}
          className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
            projectFilter === "all"
              ? "bg-indigo-600 text-white"
              : "border border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
          }`}
        >
          Tất cả
        </button>
        <button
          type="button"
          onClick={() => onProjectChange("unassigned")}
          className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
            projectFilter === "unassigned"
              ? "bg-zinc-700 text-white"
              : "border border-zinc-800 bg-zinc-950 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
          }`}
        >
          Chưa phân loại
        </button>

        {projects.map((proj) => {
          const active = projectFilter === String(proj.id);
          return (
            <div
              key={proj.id}
              className={`group/proj inline-flex items-center gap-1 rounded-lg border py-1 pl-2.5 pr-1 text-xs transition ${
                active
                  ? "border-indigo-500/70 bg-indigo-500/20 text-white"
                  : "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
              }`}
            >
              <button
                type="button"
                onClick={() => onProjectChange(String(proj.id))}
                className="inline-flex items-center gap-1.5 font-medium"
              >
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: proj.color || "#6366F1" }}
                />
                <span>{proj.name}</span>
                <span className="rounded bg-zinc-800/80 px-1.5 py-0.5 text-[10px] text-zinc-400">
                  {proj.total_count}
                </span>
              </button>
              <button
                type="button"
                onClick={() => onEditProject(proj)}
                title="Sửa dự án"
                className="rounded p-0.5 text-zinc-500 opacity-60 hover:bg-zinc-800 hover:text-white group-hover/proj:opacity-100"
              >
                <Pencil className="h-2.5 w-2.5" />
              </button>
              <button
                type="button"
                onClick={() => onDeleteProject(proj)}
                title="Xóa dự án"
                className="rounded p-0.5 text-zinc-500 opacity-60 hover:bg-rose-500/20 hover:text-rose-300 group-hover/proj:opacity-100"
              >
                <X className="h-2.5 w-2.5" />
              </button>
            </div>
          );
        })}

        <button
          type="button"
          onClick={onCreateProject}
          className="ml-auto inline-flex items-center gap-1 rounded-lg border border-dashed border-indigo-500/50 bg-indigo-500/10 px-2.5 py-1 text-xs font-medium text-indigo-200 hover:bg-indigo-500/20"
        >
          <Plus className="h-3.5 w-3.5" />
          Tạo dự án
        </button>
      </div>

      {/* Filter & View Bar */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900/50 p-2.5">
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Tìm theo tên video, tiêu đề, caption, link chương 1, preset..."
            className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-7 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
          />
          {search && (
            <button
              type="button"
              onClick={() => onSearchChange("")}
              title="Xóa từ khóa tìm kiếm"
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-zinc-500 hover:text-white"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-200">
          <ArrowDownUp className="h-3.5 w-3.5 text-indigo-400" />
          <select
            value={sortBy}
            onChange={(e) => onSortChange(e.target.value as ContentSortBy)}
            className="bg-transparent text-xs text-zinc-200 focus:outline-none"
          >
            <option value="order_asc" className="bg-zinc-900">
              Thứ tự: #1 → #N
            </option>
            <option value="newest" className="bg-zinc-900">
              Mới nhất trước
            </option>
            <option value="oldest" className="bg-zinc-900">
              Cũ nhất trước
            </option>
            <option value="title_asc" className="bg-zinc-900">
              Tên A → Z
            </option>
            <option value="title_desc" className="bg-zinc-900">
              Tên Z → A
            </option>
          </select>
        </div>

        <select
          value={originFilter}
          onChange={(e) => onOriginChange(e.target.value as ContentOriginMode | "all")}
          className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
        >
          <option value="all">Mọi nguồn</option>
          <option value="option2_auto">Kiểu 1 · Auto Reels</option>
          <option value="type2_caption_only">Kiểu 2 · Chờ gắn Video</option>
          <option value="option1_batch">Batch Preset</option>
          <option value="manual">Thủ công</option>
        </select>

        {presets.length > 0 && (
          <select
            value={presetFilter}
            onChange={(e) => onPresetChange(e.target.value)}
            className="max-w-[160px] rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Mọi Preset</option>
            {presets.map((p) => (
              <option key={p} value={p}>
                Preset: {p}
              </option>
            ))}
          </select>
        )}

        {batches.length > 0 && (
          <select
            value={batchFilter}
            onChange={(e) => onBatchChange(e.target.value)}
            className="max-w-[155px] rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Mọi Lô (Batch)</option>
            {batches.map((b) => (
              <option key={b} value={b}>
                Batch: {b}
              </option>
            ))}
          </select>
        )}

        {hasActiveFilters && (
          <button
            type="button"
            onClick={onResetFilters}
            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/35 bg-amber-500/10 px-2.5 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/20"
          >
            <RotateCcw className="h-3 w-3" />
            Xóa bộ lọc
          </button>
        )}

        {pageEntriesCount > 0 && (
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onToggleSelectPage}
              className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-300 hover:border-indigo-500/50 hover:text-white"
            >
              {allPageSelected ? "Bỏ chọn trang" : `Chọn trang (${pageEntriesCount})`}
            </button>
            <button
              type="button"
              onClick={onSelectUsedOnPage}
              className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-sky-300 hover:border-sky-500/50"
            >
              Chọn Đã dùng
            </button>
          </div>
        )}

        <div className="ml-auto flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
          <button
            type="button"
            onClick={() => onViewModeChange("grid")}
            title="Hiển thị dạng thẻ"
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition ${
              viewMode === "grid"
                ? "bg-indigo-600 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            Thẻ
          </button>
          <button
            type="button"
            onClick={() => onViewModeChange("table")}
            title="Hiển thị dạng bảng"
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs transition ${
              viewMode === "table"
                ? "bg-indigo-600 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <List className="h-3.5 w-3.5" />
            Bảng
          </button>
        </div>
      </div>
    </div>
  );
}

function SummaryCard({
  label,
  count,
  sub,
  active,
  accent,
  onClick,
}: {
  label: string;
  count: number;
  sub: string;
  active: boolean;
  accent: "indigo" | "emerald" | "violet" | "amber" | "sky" | "zinc";
  onClick: () => void;
}) {
  const accentBorder: Record<typeof accent, string> = {
    indigo: active
      ? "border-indigo-500 bg-indigo-500/15"
      : "border-zinc-800 bg-zinc-900/55 hover:border-zinc-700",
    emerald: active
      ? "border-emerald-500 bg-emerald-500/15"
      : "border-zinc-800 bg-zinc-900/55 hover:border-zinc-700",
    violet: active
      ? "border-violet-500 bg-violet-500/15"
      : "border-zinc-800 bg-zinc-900/55 hover:border-zinc-700",
    amber: active
      ? "border-amber-500 bg-amber-500/15"
      : "border-zinc-800 bg-zinc-900/55 hover:border-zinc-700",
    sky: active
      ? "border-sky-500 bg-sky-500/15"
      : "border-zinc-800 bg-zinc-900/55 hover:border-zinc-700",
    zinc: active
      ? "border-zinc-500 bg-zinc-800/80"
      : "border-zinc-800 bg-zinc-900/55 hover:border-zinc-700",
  };
  const accentText: Record<typeof accent, string> = {
    indigo: "text-indigo-300",
    emerald: "text-emerald-300",
    violet: "text-violet-300",
    amber: "text-amber-300",
    sky: "text-sky-300",
    zinc: "text-zinc-300",
  };

  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-xl border px-3 py-2.5 text-left transition ${accentBorder[accent]}`}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-[11px] font-medium text-zinc-400">{label}</span>
        <span className={`text-xl font-bold tabular-nums ${accentText[accent]}`}>{count}</span>
      </div>
      <div className="mt-0.5 truncate text-[10px] text-zinc-500">{sub}</div>
    </button>
  );
}
