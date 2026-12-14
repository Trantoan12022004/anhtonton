import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  KeyRound,
  Loader2,
  Search,
  ShieldCheck,
  UserPlus,
  X,
  Zap,
} from "lucide-react";
import { fetchAssignableCatalog, previewAssignPages } from "../api";
import type {
  PageAssignDistributionMode,
  PageAssignExecutePayload,
  PageAssignPace,
} from "../types";

const FULL_TASKS = ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"];
const CONTENT_ONLY_TASKS = ["CREATE_CONTENT", "MODERATE", "ANALYZE"];

type PagePickerFilter = "not_in_selected_tokens" | "bm_unassigned" | "all";

interface AssignPagesModalProps {
  /** Pre-selected FB Page IDs (when opened from BM Admin or Pages Overview) */
  initialFbPageIds?: string[];
  /** Pre-selected Token IDs (when opened from a specific TokenCard) */
  initialTokenIds?: number[];
  /** Optional BM ID to scope initial catalog */
  bmId?: number;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onNavigateToBmAdmin?: () => void;
  onConfirm: (payload: PageAssignExecutePayload) => void;
}

function formatDurationEstimate(seconds: number): string {
  if (seconds <= 0) return "tức thì";
  if (seconds < 60) return `~${seconds} giây`;
  const mins = Math.floor(seconds / 60);
  const rem = seconds % 60;
  return rem > 0 ? `~${mins} phút ${rem} giây` : `~${mins} phút`;
}

export function AssignPagesModal({
  initialFbPageIds = [],
  initialTokenIds = [],
  bmId,
  isSubmitting,
  error,
  onClose,
  onNavigateToBmAdmin,
  onConfirm,
}: AssignPagesModalProps) {
  const lockedPagesMode = initialFbPageIds.length > 0;
  const [selectedFbPageIds, setSelectedFbPageIds] = useState<string[]>(initialFbPageIds);
  const [selectedTokenIds, setSelectedTokenIds] = useState<number[]>(initialTokenIds);
  const [manualPageIdsText, setManualPageIdsText] = useState("");
  const [showManualInput, setShowManualInput] = useState(false);
  const [pageSearch, setPageSearch] = useState("");
  const [pageFilter, setPageFilter] = useState<PagePickerFilter>(
    initialTokenIds.length > 0 ? "not_in_selected_tokens" : "all",
  );
  const [taskPreset, setTaskPreset] = useState<"full" | "content_only">("full");
  const [pacePreset, setPacePreset] = useState<PageAssignPace>("batch_fast");
  const [distributionMode, setDistributionMode] =
    useState<PageAssignDistributionMode>("all_to_all");
  const [maxPagesPerToken, setMaxPagesPerToken] = useState<number>(100);
  const [quickPickCount, setQuickPickCount] = useState<number>(100);
  const [autoSyncTokens, setAutoSyncTokens] = useState(true);

  const catalogQuery = useQuery({
    queryKey: ["fb-assign-catalog", bmId ?? "all"],
    queryFn: () => fetchAssignableCatalog({ bmId }),
  });

  const manualIds = useMemo(() => {
    return Array.from(
      new Set(
        manualPageIdsText
          .split(/[\s,;]+/)
          .map((s) => s.trim())
          .filter((s) => /^\d{5,}$/.test(s)),
      ),
    );
  }, [manualPageIdsText]);

  const effectiveFbPageIds = useMemo(() => {
    return Array.from(new Set([...selectedFbPageIds, ...manualIds]));
  }, [selectedFbPageIds, manualIds]);

  const safeMaxPagesPerToken = Math.max(1, Math.min(500, Number(maxPagesPerToken) || 100));

  const previewQuery = useQuery({
    queryKey: [
      "fb-assign-preview",
      effectiveFbPageIds,
      selectedTokenIds,
      distributionMode,
      safeMaxPagesPerToken,
    ],
    queryFn: () =>
      previewAssignPages({
        fb_page_ids: effectiveFbPageIds,
        token_ids: selectedTokenIds,
        distribution_mode: distributionMode,
        max_pages_per_token: safeMaxPagesPerToken,
      }),
    enabled: effectiveFbPageIds.length > 0 && selectedTokenIds.length > 0,
  });

  const catalog = catalogQuery.data;
  const preview = previewQuery.data;

  const filteredCatalogPages = useMemo(() => {
    const all = catalog?.pages ?? [];
    const q = pageSearch.trim().toLowerCase();
    return all.filter((p) => {
      if (q && !p.name.toLowerCase().includes(q) && !p.fb_page_id.toLowerCase().includes(q)) {
        return false;
      }
      if (pageFilter === "bm_unassigned") {
        return p.assigned_su_ids.length === 0 && !p.is_excluded;
      }
      if (pageFilter === "not_in_selected_tokens" && selectedTokenIds.length > 0) {
        return selectedTokenIds.some((tid) => !p.linked_token_ids.includes(tid));
      }
      return true;
    });
  }, [catalog?.pages, pageSearch, pageFilter, selectedTokenIds]);

  const togglePage = (pid: string) => {
    setSelectedFbPageIds((prev) =>
      prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid],
    );
  };

  const toggleAllVisiblePages = () => {
    const visIds = filteredCatalogPages.map((p) => p.fb_page_id);
    const allChecked = visIds.length > 0 && visIds.every((id) => selectedFbPageIds.includes(id));
    if (allChecked) {
      const visSet = new Set(visIds);
      setSelectedFbPageIds((prev) => prev.filter((id) => !visSet.has(id)));
    } else {
      setSelectedFbPageIds((prev) => Array.from(new Set([...prev, ...visIds])));
    }
  };

  const quickSelectNPages = (count: number) => {
    const target = Math.max(1, Math.min(500, Math.floor(count)));
    const visIds = filteredCatalogPages.map((p) => p.fb_page_id);
    setSelectedFbPageIds(visIds.slice(0, target));
  };

  const fillRemainingSlotsForSelectedTokens = () => {
    if (!catalog || selectedTokenIds.length === 0) return;
    const totalRemaining = selectedTokenIds.reduce((acc, tid) => {
      const tok = catalog.tokens.find((t) => t.token_id === tid);
      const cur = tok?.page_count ?? 0;
      return acc + Math.max(0, safeMaxPagesPerToken - cur);
    }, 0);
    if (totalRemaining <= 0) return;
    quickSelectNPages(totalRemaining);
  };

  const toggleToken = (tid: number) => {
    setSelectedTokenIds((prev) =>
      prev.includes(tid) ? prev.filter((x) => x !== tid) : [...prev, tid],
    );
  };

  const estimatedSecs = preview
    ? pacePreset === "batch_fast"
      ? preview.estimated_seconds_batch_fast
      : pacePreset === "ultra_safe"
        ? preview.estimated_seconds_ultra_safe
        : preview.estimated_seconds_safe
    : 0;

  const canSubmit =
    !isSubmitting &&
    effectiveFbPageIds.length > 0 &&
    selectedTokenIds.length > 0 &&
    Boolean(preview) &&
    (preview?.new_pairs_count ?? 0) > 0 &&
    (preview?.remote_supported_count ?? 0) > 0 &&
    !(preview?.exceeds_batch_limit ?? false);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    onConfirm({
      fb_page_ids: effectiveFbPageIds,
      token_ids: selectedTokenIds,
      tasks: taskPreset === "full" ? FULL_TASKS : CONTENT_ONLY_TASKS,
      pace_preset: pacePreset,
      distribution_mode: distributionMode,
      max_pages_per_token: safeMaxPagesPerToken,
      auto_sync_tokens: autoSyncTokens,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
              <UserPlus className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                Thêm (Gán) Fanpage vào System User Token
              </h2>
              <p className="text-xs text-zinc-400">
                Hỗ trợ <strong>Meta Graph Batch API</strong> (gom 20 Page/lô, tới 500 lượt/đợt) và chia đều linh hoạt N Page/Token, rồi tự đồng bộ lại Page Access Token.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {catalogQuery.isLoading ? (
          <div className="flex items-center justify-center py-12 text-xs text-zinc-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải danh sách Fanpage BM &amp; Token...
          </div>
        ) : catalogQuery.error ? (
          <div className="mt-4 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
            {(catalogQuery.error as Error).message}
          </div>
        ) : catalog ? (
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            {!catalog.has_active_bm_admin && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-200">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 text-amber-300" />
                  <span>
                    Chưa có <strong>BM Admin Token</strong> đang hoạt động. Bạn cần kết nối BM Admin ở tab{" "}
                    <strong>Quản trị BM</strong> để cấp quyền Page cho System User.
                  </span>
                </div>
                {onNavigateToBmAdmin && (
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onNavigateToBmAdmin();
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-400/40 bg-black/25 px-2.5 py-1 text-[11px] font-medium text-amber-100 hover:bg-black/40"
                  >
                    <KeyRound className="h-3 w-3" /> Mở Quản trị BM
                  </button>
                )}
              </div>
            )}

            {/* 1. Target Tokens */}
            <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
              <div className="flex items-center justify-between text-xs font-semibold text-zinc-200">
                <span>1. Chọn Token (System User) nhận Page ({selectedTokenIds.length} đã chọn)</span>
                {catalog.tokens.length > 0 && (
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedTokenIds((prev) =>
                        prev.length === catalog.tokens.length
                          ? []
                          : catalog.tokens.map((t) => t.token_id),
                      )
                    }
                    className="text-[11px] font-normal text-indigo-300 hover:underline"
                  >
                    {selectedTokenIds.length === catalog.tokens.length ? "Bỏ chọn hết" : "Chọn tất cả"}
                  </button>
                )}
              </div>

              {catalog.tokens.length === 0 ? (
                <div className="rounded-lg border border-dashed border-zinc-800 p-3 text-center text-xs text-zinc-500">
                  Chưa có System User Token nào trong hệ thống.
                </div>
              ) : (
                <div className="max-h-40 space-y-1.5 overflow-y-auto pr-1">
                  {catalog.tokens.map((tok) => {
                    const checked = selectedTokenIds.includes(tok.token_id);
                    return (
                      <label
                        key={tok.token_id}
                        className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs transition ${
                          checked
                            ? "border-emerald-500/50 bg-emerald-500/10 text-white"
                            : "border-zinc-800 bg-zinc-900/50 text-zinc-300 hover:border-zinc-700"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleToken(tok.token_id)}
                            className="accent-emerald-500"
                          />
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5 font-medium">
                              <span className="truncate">{tok.token_name}</span>
                              {tok.group_name && (
                                <span
                                  className="rounded-full px-1.5 py-0.5 text-[10px] text-white"
                                  style={{ backgroundColor: `${tok.group_color ?? "#6366f1"}40` }}
                                >
                                  {tok.group_name}
                                </span>
                              )}
                              {tok.is_locked && (
                                <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] text-rose-300">
                                  Đang khóa
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] text-zinc-500">
                              Đang quản lý {tok.page_count} Page
                              {tok.fb_user_id ? ` · SU: ${tok.fb_user_id}` : " · Thiếu SU ID"}
                            </div>
                          </div>
                        </div>
                        <div className="shrink-0">
                          {tok.can_remote_assign ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                              <CheckCircle2 className="h-3 w-3" />
                              {tok.remote_assign_via || "Hợp lệ"}
                            </span>
                          ) : (
                            <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
                              Thiếu BM Admin
                            </span>
                          )}
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>

            {/* 2. Pages Picker (or summary when pre-selected) */}
            <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-zinc-200">
                  2. Chọn Fanpage cần thêm ({effectiveFbPageIds.length} Page đã chọn)
                </span>
                <button
                  type="button"
                  onClick={() => setShowManualInput((prev) => !prev)}
                  className="text-[11px] text-indigo-300 hover:underline"
                >
                  {showManualInput ? "Ẩn nhập Page ID tay" : "+ Nhập Page ID thủ công"}
                </button>
              </div>

              {!lockedPagesMode && (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative flex-1 min-w-[180px]">
                      <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
                      <input
                        type="text"
                        value={pageSearch}
                        onChange={(e) => setPageSearch(e.target.value)}
                        placeholder="Tìm tên Page hoặc Page ID..."
                        className="w-full rounded-lg border border-zinc-700 bg-zinc-900 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                    <select
                      value={pageFilter}
                      onChange={(e) => setPageFilter(e.target.value as PagePickerFilter)}
                      className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
                    >
                      <option value="not_in_selected_tokens">Chưa gắn vào Token đang chọn</option>
                      <option value="bm_unassigned">Chưa chỉ định trong BM</option>
                      <option value="all">Tất cả Page ({catalog.pages.length})</option>
                    </select>
                    <button
                      type="button"
                      onClick={toggleAllVisiblePages}
                      className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-[11px] text-zinc-200 hover:bg-zinc-800"
                    >
                      Chọn/Bỏ hết ({filteredCatalogPages.length})
                    </button>
                  </div>

                  {/* Quick-select flexible N pages */}
                  <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-zinc-800/90 bg-zinc-900/50 px-2.5 py-2 text-[11px]">
                    <span className="text-zinc-400">Chọn nhanh:</span>
                    <input
                      type="number"
                      min={1}
                      max={500}
                      value={quickPickCount}
                      onChange={(e) => setQuickPickCount(Number(e.target.value))}
                      className="w-16 rounded border border-zinc-700 bg-zinc-950 px-2 py-0.5 text-center text-xs text-white focus:border-emerald-500 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => quickSelectNPages(quickPickCount)}
                      className="rounded-md bg-emerald-600/25 px-2 py-0.5 font-medium text-emerald-200 hover:bg-emerald-600/40"
                    >
                      Lấy {Math.max(1, Math.min(500, Math.floor(quickPickCount || 1)))} Page đầu
                    </button>
                    {[20, 50, 100].map((n) => (
                      <button
                        key={n}
                        type="button"
                        onClick={() => {
                          setQuickPickCount(n);
                          quickSelectNPages(n);
                        }}
                        className="rounded-md border border-zinc-700 bg-zinc-950 px-2 py-0.5 text-zinc-300 hover:bg-zinc-800"
                      >
                        {n}
                      </button>
                    ))}
                    {selectedTokenIds.length > 0 && (
                      <button
                        type="button"
                        onClick={fillRemainingSlotsForSelectedTokens}
                        className="rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 text-indigo-200 hover:bg-indigo-500/25"
                        title={`Tự lấy đúng số Page còn thiếu để các Token đang chọn đạt mức ${safeMaxPagesPerToken} Page/Token`}
                      >
                        Đủ mức {safeMaxPagesPerToken}/Token
                      </button>
                    )}
                    {selectedFbPageIds.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setSelectedFbPageIds([])}
                        className="ml-auto text-zinc-400 hover:text-rose-300"
                      >
                        Bỏ chọn ({selectedFbPageIds.length})
                      </button>
                    )}
                  </div>

                  {filteredCatalogPages.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-zinc-800 p-4 text-center text-xs text-zinc-500">
                      Không có Page nào khớp bộ lọc. Bạn có thể đổi bộ lọc hoặc bấm &ldquo;+ Nhập Page ID thủ công&rdquo;.
                    </div>
                  ) : (
                    <div className="max-h-44 space-y-1 overflow-y-auto pr-1">
                      {filteredCatalogPages.map((p) => {
                        const checked = selectedFbPageIds.includes(p.fb_page_id);
                        return (
                          <label
                            key={p.fb_page_id}
                            className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-xs transition ${
                              checked
                                ? "border-emerald-500/45 bg-emerald-500/10 text-white"
                                : "border-zinc-800/80 bg-zinc-900/50 text-zinc-300 hover:border-zinc-700"
                            }`}
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => togglePage(p.fb_page_id)}
                                className="accent-emerald-500"
                              />
                              <div className="min-w-0">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="truncate font-medium">{p.name}</span>
                                  {p.ownership_type && (
                                    <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-400">
                                      {p.ownership_type === "owned" ? "Owned" : "Client"}
                                    </span>
                                  )}
                                </div>
                                <div className="font-mono text-[10px] text-zinc-500">
                                  {p.fb_page_id}
                                  {p.bm_name ? ` · ${p.bm_name}` : ""}
                                </div>
                              </div>
                            </div>
                            <span className="shrink-0 text-[10px] text-zinc-400">
                              {p.linked_token_ids.length} Token
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  )}
                </>
              )}

              {lockedPagesMode && (
                <div className="max-h-32 space-y-1 overflow-y-auto pr-1 text-xs">
                  {selectedFbPageIds.map((pid) => {
                    const found = catalog.pages.find((p) => p.fb_page_id === pid);
                    return (
                      <div
                        key={pid}
                        className="flex items-center justify-between gap-2 rounded-lg bg-zinc-900/70 px-2.5 py-1.5"
                      >
                        <div className="min-w-0">
                          <div className="truncate font-medium text-zinc-200">
                            {found?.name || `Page ${pid}`}
                          </div>
                          <div className="font-mono text-[10px] text-zinc-500">{pid}</div>
                        </div>
                        <span className="shrink-0 text-[10px] text-zinc-400">
                          {found ? `${found.linked_token_ids.length} Token hiện có` : "BM Page"}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}

              {showManualInput && (
                <div className="space-y-1 pt-1">
                  <textarea
                    rows={2}
                    value={manualPageIdsText}
                    onChange={(e) => setManualPageIdsText(e.target.value)}
                    placeholder="Dán danh sách Facebook Page ID (cách nhau bởi dấu phẩy hoặc xuống dòng)..."
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 p-2 font-mono text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
                  />
                  {manualIds.length > 0 && (
                    <div className="text-[11px] text-emerald-300">
                      Đã nhận diện thêm {manualIds.length} Page ID thủ công.
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* 3. Distribution Mode, Permissions & Pace */}
            <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-zinc-200">
                  3. Chế độ phân bổ, Quyền gán &amp; Nhịp độ chống spam BM
                </span>
                {preview && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-zinc-800 px-2.5 py-0.5 text-[11px] text-amber-300">
                    <Clock className="h-3 w-3" />
                    Ước tính: {formatDurationEstimate(estimatedSecs)}
                  </span>
                )}
              </div>

              {/* Distribution mode */}
              <div className="grid gap-2 sm:grid-cols-2">
                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    distributionMode === "all_to_all"
                      ? "border-sky-500/60 bg-sky-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-dist"
                    checked={distributionMode === "all_to_all"}
                    onChange={() => setDistributionMode("all_to_all")}
                    className="mt-0.5 accent-sky-500"
                  />
                  <div>
                    <div className="font-medium">Gán toàn bộ Page vào mọi Token đã chọn</div>
                    <div className="text-[10px] text-zinc-400">
                      Dùng khi gắn 1 nhóm Page vào 1 Token hoặc thêm Token dự phòng chung.
                    </div>
                  </div>
                </label>

                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    distributionMode === "distribute_balanced"
                      ? "border-sky-500/60 bg-sky-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-dist"
                    checked={distributionMode === "distribute_balanced"}
                    onChange={() => setDistributionMode("distribute_balanced")}
                    className="mt-0.5 accent-sky-500"
                  />
                  <div>
                    <div className="font-medium">Chia đều 1-1 theo mức tối đa / Token</div>
                    <div className="text-[10px] text-zinc-400">
                      Mỗi Page chỉ gán vào 1 Token còn slot trống (không trùng lặp).
                    </div>
                  </div>
                </label>
              </div>

              {distributionMode === "distribute_balanced" && (
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-sky-500/25 bg-sky-500/5 px-3 py-2 text-xs">
                  <span className="text-zinc-300">Mức tối đa mỗi Token (linh hoạt):</span>
                  <input
                    type="number"
                    min={1}
                    max={500}
                    value={maxPagesPerToken}
                    onChange={(e) => setMaxPagesPerToken(Number(e.target.value))}
                    className="w-20 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-center text-xs font-semibold text-white focus:border-sky-500 focus:outline-none"
                  />
                  <span className="text-[11px] text-zinc-400">Page/Token</span>
                  <div className="flex items-center gap-1">
                    {[20, 50, 100, 200].map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => setMaxPagesPerToken(preset)}
                        className={`rounded px-2 py-0.5 text-[11px] ${
                          safeMaxPagesPerToken === preset
                            ? "bg-sky-600 text-white"
                            : "bg-zinc-800 text-zinc-300 hover:bg-zinc-700"
                        }`}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid gap-2 sm:grid-cols-2">
                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    taskPreset === "full"
                      ? "border-emerald-500/60 bg-emerald-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-tasks"
                    checked={taskPreset === "full"}
                    onChange={() => setTaskPreset("full")}
                    className="mt-0.5 accent-emerald-500"
                  />
                  <div>
                    <div className="font-medium">Full quyền (Khuyên dùng)</div>
                    <div className="text-[10px] text-zinc-400">
                      MANAGE, CREATE_CONTENT, MODERATE, ADVERTISE, ANALYZE (đăng bài, đổi avatar, thống kê)
                    </div>
                  </div>
                </label>

                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    taskPreset === "content_only"
                      ? "border-emerald-500/60 bg-emerald-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-tasks"
                    checked={taskPreset === "content_only"}
                    onChange={() => setTaskPreset("content_only")}
                    className="mt-0.5 accent-emerald-500"
                  />
                  <div>
                    <div className="font-medium">Chỉ đăng bài &amp; Thống kê</div>
                    <div className="text-[10px] text-zinc-400">
                      CREATE_CONTENT, MODERATE, ANALYZE (dùng cho Page đối tác không có MANAGE)
                    </div>
                  </div>
                </label>
              </div>

              <div className="grid gap-2 sm:grid-cols-3">
                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    pacePreset === "batch_fast"
                      ? "border-emerald-500/70 bg-emerald-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-pace"
                    checked={pacePreset === "batch_fast"}
                    onChange={() => setPacePreset("batch_fast")}
                    className="mt-0.5 accent-emerald-500"
                  />
                  <div>
                    <div className="flex items-center gap-1 font-medium">
                      <Zap className="h-3 w-3 text-emerald-400" />
                      Batch Nhanh (20/lô)
                    </div>
                    <div className="text-[10px] text-zinc-400">
                      Graph Batch API · nghỉ 6–12s/lô · ~1 phút cho 100 Page
                    </div>
                  </div>
                </label>

                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    pacePreset === "safe"
                      ? "border-indigo-500/60 bg-indigo-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-pace"
                    checked={pacePreset === "safe"}
                    onChange={() => setPacePreset("safe")}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="font-medium">An toàn chuẩn</div>
                    <div className="text-[10px] text-zinc-400">
                      Tuần tự 4–8s/lệnh · nghỉ 25–45s mỗi 10 lệnh
                    </div>
                  </div>
                </label>

                <label
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                    pacePreset === "ultra_safe"
                      ? "border-indigo-500/60 bg-indigo-500/10 text-white"
                      : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="assign-pace"
                    checked={pacePreset === "ultra_safe"}
                    onChange={() => setPacePreset("ultra_safe")}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="font-medium">Siêu an toàn</div>
                    <div className="text-[10px] text-zinc-400">
                      Tuần tự 8–15s/lệnh · giãn gấp đôi khi Usage &gt; 35%
                    </div>
                  </div>
                </label>
              </div>

              <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
                <input
                  type="checkbox"
                  checked={autoSyncTokens}
                  onChange={(e) => setAutoSyncTokens(e.target.checked)}
                  className="accent-emerald-500"
                />
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                <span>Tự động quét lại Token ngay sau khi gán để lấy Page Access Token sẵn sàng đăng bài</span>
              </label>
            </div>

            {/* Preview summary & warnings */}
            {preview && (
              <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-3 text-zinc-300">
                  <span>
                    Lượt gán mới: <strong className="text-emerald-300">{preview.new_pairs_count}</strong>
                  </span>
                  <span>
                    Đã gắn sẵn (tự bỏ qua):{" "}
                    <strong className="text-amber-300">{preview.already_assigned_count}</strong>
                  </span>
                  <span>
                    Hợp lệ BM Admin:{" "}
                    <strong className="text-white">{preview.remote_supported_count}</strong>
                  </span>
                  {preview.skipped_by_cap_count > 0 && (
                    <span>
                      Vượt mức {preview.max_pages_per_token}/Token (để đợt sau):{" "}
                      <strong className="text-sky-300">{preview.skipped_by_cap_count}</strong>
                    </span>
                  )}
                </div>
                {preview.warnings.length > 0 && (
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-[11px] text-amber-200">
                    {preview.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {error && (
              <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
                {error}
              </div>
            )}

            {/* Footer */}
            <div className="flex items-center justify-end gap-2 border-t border-zinc-800 pt-3">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
              >
                Hủy
              </button>
              <button
                type="submit"
                disabled={!canSubmit}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-45"
              >
                <UserPlus className="h-3.5 w-3.5" />
                {isSubmitting
                  ? "Đang khởi tạo..."
                  : `Thêm Page vào Token (${preview?.remote_supported_count ?? 0} lượt mới)`}
              </button>
            </div>
          </form>
        ) : null}
      </div>
    </div>
  );
}
