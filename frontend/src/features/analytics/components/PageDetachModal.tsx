import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  Clock,
  KeyRound,
  ShieldAlert,
  ShieldCheck,
  Unlink2,
  X,
} from "lucide-react";
import { previewDetachPages } from "../api";
import type {
  PageDetachExecutePayload,
  PageDetachMode,
  PageDetachPace,
} from "../types";

interface PageDetachModalProps {
  pageIds: number[];
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onNavigateToTokens?: () => void;
  onConfirm: (payload: PageDetachExecutePayload) => void;
}

function formatDurationEstimate(seconds: number): string {
  if (seconds <= 0) return "tức thì";
  if (seconds < 60) return `~${seconds} giây`;
  const mins = Math.floor(seconds / 60);
  const rem = seconds % 60;
  return rem > 0 ? `~${mins} phút ${rem} giây` : `~${mins} phút`;
}

function estimateMetaSeconds(pairCount: number, pace: PageDetachPace): number {
  if (pairCount <= 0) return 0;
  const avgDelay = pace === "ultra_safe" ? 11.5 : 6.0;
  const batchRests = Math.max(0, Math.floor((pairCount - 1) / 10));
  return Math.round(pairCount * 1.0 + Math.max(0, pairCount - 1) * avgDelay + batchRests * 35);
}

export function PageDetachModal({
  pageIds,
  isSubmitting,
  error,
  onClose,
  onNavigateToTokens,
  onConfirm,
}: PageDetachModalProps) {
  const [mode, setMode] = useState<PageDetachMode>("meta_and_local");
  const [removeFromBm, setRemoveFromBm] = useState<boolean>(false);
  const [pacePreset, setPacePreset] = useState<PageDetachPace>("safe");
  const [allTokensMode, setAllTokensMode] = useState(true);
  const [selectedTokenIds, setSelectedTokenIds] = useState<number[]>([]);
  const [purgeOrphanPages, setPurgeOrphanPages] = useState(true);
  const [reason, setReason] = useState("");

  const previewQuery = useQuery({
    queryKey: ["analytics-detach-preview", pageIds],
    queryFn: () => previewDetachPages(pageIds),
  });

  const preview = previewQuery.data;

  const effectiveRemoveFromBm = mode === "meta_and_local" && removeFromBm;

  const activeTokenIdSet = useMemo(() => {
    if (!preview) return new Set<number>();
    if (allTokensMode || effectiveRemoveFromBm) {
      return new Set(preview.tokens.map((t) => t.token_id));
    }
    return new Set(selectedTokenIds);
  }, [preview, allTokensMode, effectiveRemoveFromBm, selectedTokenIds]);

  const selectionStats = useMemo(() => {
    if (!preview) {
      return {
        totalPairs: 0,
        remotePairs: 0,
        missingBmPairs: 0,
        affectedPages: 0,
        bmRemovablePages: 0,
        bmMissingPages: 0,
        totalMetaOps: 0,
        exceedsLimit: false,
      };
    }
    let totalPairs = 0;
    let remotePairs = 0;
    let affectedPages = 0;
    for (const p of preview.pages) {
      let pageHasMatch = false;
      for (const lt of p.linked_tokens) {
        if (!activeTokenIdSet.has(lt.token_id)) continue;
        totalPairs += 1;
        pageHasMatch = true;
        if (lt.can_remote_unassign) remotePairs += 1;
      }
      if (pageHasMatch || effectiveRemoveFromBm) affectedPages += 1;
    }
    const bmRemovablePages = effectiveRemoveFromBm ? preview.bm_removable_pages_count : 0;
    const bmMissingPages = effectiveRemoveFromBm
      ? Math.max(0, preview.pages.length - preview.bm_removable_pages_count)
      : 0;
    const totalPlannedOps = totalPairs + (effectiveRemoveFromBm ? preview.pages.length : 0);
    const totalMetaOps = remotePairs + bmRemovablePages;
    return {
      totalPairs,
      remotePairs,
      missingBmPairs: totalPairs - remotePairs,
      affectedPages,
      bmRemovablePages,
      bmMissingPages,
      totalMetaOps,
      exceedsLimit: totalPlannedOps > preview.max_pairs_per_job,
    };
  }, [preview, activeTokenIdSet, effectiveRemoveFromBm]);

  const toggleTokenId = (tid: number) => {
    if (effectiveRemoveFromBm) return;
    if (allTokensMode && preview) {
      const next = preview.tokens
        .map((t) => t.token_id)
        .filter((id) => id !== tid);
      setAllTokensMode(false);
      setSelectedTokenIds(next);
      return;
    }
    setSelectedTokenIds((prev) =>
      prev.includes(tid) ? prev.filter((id) => id !== tid) : [...prev, tid],
    );
  };

  const estimatedSecs = useMemo(
    () =>
      mode === "meta_and_local"
        ? estimateMetaSeconds(selectionStats.totalMetaOps, pacePreset)
        : 0,
    [mode, selectionStats.totalMetaOps, pacePreset],
  );

  const canSubmit =
    Boolean(preview) &&
    !isSubmitting &&
    (selectionStats.totalPairs > 0 || effectiveRemoveFromBm) &&
    !(mode === "meta_and_local" && selectionStats.exceedsLimit) &&
    !(mode === "meta_and_local" && selectionStats.totalMetaOps === 0);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    onConfirm({
      page_ids: pageIds,
      token_ids: allTokensMode || effectiveRemoveFromBm ? null : selectedTokenIds,
      mode,
      remove_from_bm: effectiveRemoveFromBm,
      pace_preset: pacePreset,
      purge_orphan_pages: purgeOrphanPages,
      reason: reason.trim() || null,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-rose-500/15 text-rose-400">
              <Unlink2 className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                Gỡ {pageIds.length === 1 ? "Fanpage" : `${pageIds.length} Fanpage`} khỏi Token
              </h2>
              <p className="text-xs text-zinc-400">
                Chạy tuần tự kèm giãn cách chống spam &amp; Circuit Breaker bảo vệ Business Manager.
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

        {previewQuery.isLoading ? (
          <div className="py-12 text-center text-xs text-zinc-400">
            Đang kiểm tra danh sách Token &amp; quyền BM Admin cho {pageIds.length} Fanpage...
          </div>
        ) : previewQuery.error ? (
          <div className="mt-4 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
            {(previewQuery.error as Error).message}
          </div>
        ) : preview ? (
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            {/* 1. Detach Mode Selector */}
            <div className="space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                1. Chọn chế độ gỡ
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setMode("meta_and_local")}
                  className={`flex flex-col rounded-xl border p-3 text-left transition ${
                    mode === "meta_and_local"
                      ? "border-rose-500 bg-rose-500/15 text-white"
                      : "border-zinc-800 bg-zinc-950/60 text-zinc-300 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-center gap-1.5 text-xs font-semibold">
                    <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />
                    <span>Gỡ thật trên Meta BM + App</span>
                  </div>
                  <span className="mt-1 text-[11px] leading-snug text-zinc-400">
                    Thu hồi quyền Page khỏi System User trên Meta Business Manager qua BM Admin Token (tuần tự + chống spam).
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setMode("local_only");
                    setRemoveFromBm(false);
                  }}
                  className={`flex flex-col rounded-xl border p-3 text-left transition ${
                    mode === "local_only"
                      ? "border-indigo-500 bg-indigo-500/15 text-white"
                      : "border-zinc-800 bg-zinc-950/60 text-zinc-300 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-center gap-1.5 text-xs font-semibold">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                    <span>Chỉ gỡ trên App (0 gọi API Meta)</span>
                  </div>
                  <span className="mt-1 text-[11px] leading-snug text-zinc-400">
                    An toàn tuyệt đối 100%, không chạm BM thật. Tự chặn đồng bộ để lần sync sau không kéo lại Page này.
                  </span>
                </button>
              </div>
            </div>

            {/* 2. Anti-Spam Pace Settings (for Meta remote unassign) */}
            {mode === "meta_and_local" && (
              <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-zinc-200">
                    2. Nhịp độ chống spam &amp; Bảo vệ BM
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-zinc-800 px-2.5 py-0.5 text-[11px] text-amber-300">
                    <Clock className="h-3 w-3" />
                    Ước tính: {formatDurationEstimate(estimatedSecs)}
                  </span>
                </div>

                <div className="grid gap-2 sm:grid-cols-2">
                  <label
                    className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                      pacePreset === "safe"
                        ? "border-indigo-500/60 bg-indigo-500/10 text-white"
                        : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                    }`}
                  >
                    <input
                      type="radio"
                      name="detach-pace"
                      checked={pacePreset === "safe"}
                      onChange={() => setPacePreset("safe")}
                      className="mt-0.5"
                    />
                    <div>
                      <div className="font-medium">An toàn chuẩn (Khuyên dùng)</div>
                      <div className="text-[10px] text-zinc-400">
                        4–8 giây/lệnh · nghỉ 25–45s mỗi 10 lệnh · tự dừng nếu Usage &gt; 50%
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
                      name="detach-pace"
                      checked={pacePreset === "ultra_safe"}
                      onChange={() => setPacePreset("ultra_safe")}
                      className="mt-0.5"
                    />
                    <div>
                      <div className="font-medium">Siêu an toàn (BM lớn / nhiều Page)</div>
                      <div className="text-[10px] text-zinc-400">
                        8–15 giây/lệnh · nghỉ 25–45s mỗi 10 lệnh · tự giãn gấp đôi khi Usage &gt; 35%
                      </div>
                    </div>
                  </label>
                </div>

                <div className="text-[11px] text-zinc-400">
                  Cơ chế bảo vệ: chạy tuần tự <strong>1 lệnh/lần</strong> (không gọi song song), giới hạn tối đa{" "}
                  <strong>{preview.max_pairs_per_job} lệnh/job</strong>, tự kích hoạt <strong>Circuit Breaker</strong> dừng ngay lập tức nếu Meta báo #368 / #613 / #80001.
                </div>

                {/* Optional: Remove Page straight from Business Manager */}
                <div
                  className={`rounded-xl border p-3 transition ${
                    removeFromBm
                      ? "border-rose-500/60 bg-rose-950/30"
                      : "border-zinc-800 bg-zinc-900/60"
                  }`}
                >
                  <label className="flex cursor-pointer items-start gap-2.5 text-xs">
                    <input
                      type="checkbox"
                      checked={removeFromBm}
                      disabled={preview.bm_removable_pages_count === 0}
                      onChange={(e) => {
                        const checked = e.target.checked;
                        setRemoveFromBm(checked);
                        if (checked) {
                          setAllTokensMode(true);
                        }
                      }}
                      className="mt-0.5 h-4 w-4 accent-rose-500 disabled:opacity-40"
                    />
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5 font-semibold text-rose-200">
                        <Building2 className="h-3.5 w-3.5 text-rose-400" />
                        <span>Gỡ luôn Page khỏi Business Manager (BM)</span>
                        <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
                          {preview.bm_removable_pages_count}/{preview.pages.length} Page khớp BM Admin
                        </span>
                      </div>
                      <p className="text-[11px] leading-snug text-zinc-400">
                        {preview.bm_removable_pages_count === 0
                          ? "Chưa có kết nối BM Admin Token khớp với các Page đã chọn (hãy kết nối ở tab Token → Quản trị BM)."
                          : "Mặc định tắt để tránh xóa nhầm tài sản BM. Khi bật, hệ thống sẽ gỡ sạch toàn bộ Token đang gắn của từng Page rồi gọi DELETE /{business_id}/pages để gỡ thẳng Page khỏi BM."}
                      </p>
                      {removeFromBm && (
                        <div className="mt-1.5 rounded-lg border border-rose-500/35 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-200">
                          <strong>Cảnh báo:</strong> Mọi System User / Token thuộc BM đó sẽ mất quyền trên các Page đã chọn.
                          {preview.bm_owned_pages_count > 0 && (
                            <span className="block mt-0.5 text-amber-200">
                              Có <strong>{preview.bm_owned_pages_count} Page dạng Owned</strong>: nếu Meta chặn gỡ bằng API (Primary Page, gắn Instagram #42001, 2FA #415...), app sẽ giữ Token sống và hiện nút <strong>Mở Business Settings</strong> để bạn gỡ tay 1 click.
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  </label>
                </div>
              </div>
            )}

            {/* 3. Select Tokens to Detach From */}
            <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-zinc-200">
                  {mode === "meta_and_local" ? "3." : "2."} Chọn Token cần gỡ Page ra khỏi ({preview.tokens.length} Token liên kết)
                </span>
                <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-indigo-300">
                  <input
                    type="checkbox"
                    checked={allTokensMode || effectiveRemoveFromBm}
                    disabled={effectiveRemoveFromBm}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setAllTokensMode(checked);
                      if (!checked) {
                        setSelectedTokenIds(preview.tokens.map((t) => t.token_id));
                      }
                    }}
                  />
                  <span>
                    {effectiveRemoveFromBm
                      ? "Tự động gỡ sạch tất cả Token (bắt buộc khi gỡ khỏi BM)"
                      : "Gỡ khỏi tất cả Token đang gắn"}
                  </span>
                </label>
              </div>

              {preview.tokens.length === 0 ? (
                <div className="rounded-lg border border-dashed border-zinc-800 p-3 text-center text-xs text-zinc-500">
                  Các Fanpage đã chọn hiện không gắn với Token nào.
                </div>
              ) : (
                <div className="max-h-40 space-y-1.5 overflow-y-auto pr-1">
                  {preview.tokens.map((tok) => {
                    const checked = activeTokenIdSet.has(tok.token_id);
                    const fullRemote = tok.remote_supported_count === tok.page_count_in_selection;
                    return (
                      <label
                        key={tok.token_id}
                        className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs transition ${
                          checked
                            ? "border-indigo-500/45 bg-indigo-500/10 text-white"
                            : "border-zinc-800 bg-zinc-900/50 text-zinc-400"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={effectiveRemoveFromBm}
                            onChange={() => toggleTokenId(tok.token_id)}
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
                              Gắn trên {tok.page_count_in_selection} Page đã chọn
                              {tok.fb_user_id ? ` · SU: ${tok.fb_user_id}` : ""}
                            </div>
                          </div>
                        </div>

                        <div className="shrink-0 text-right">
                          {fullRemote ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                              <CheckCircle2 className="h-3 w-3" />
                              {tok.remote_unassign_via || "Gỡ được trên Meta"}
                            </span>
                          ) : tok.remote_supported_count > 0 ? (
                            <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] text-amber-300">
                              Meta: {tok.remote_supported_count}/{tok.page_count_in_selection} Page
                            </span>
                          ) : (
                            <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
                              Thiếu BM Admin (chỉ gỡ App)
                            </span>
                          )}
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>

            {/* 4. Selected Pages Preview */}
            <div className="space-y-1.5 rounded-xl border border-zinc-800 bg-zinc-950/50 p-3">
              <div className="flex items-center justify-between text-[11px] font-medium text-zinc-400">
                <span>
                  Danh sách Fanpage ({selectionStats.affectedPages}/{preview.pages.length} Page ·{" "}
                  {selectionStats.totalPairs} liên kết Page–Token)
                </span>
              </div>
              <div className="max-h-32 space-y-1 overflow-y-auto pr-1 text-xs">
                {preview.pages.map((p) => {
                  const matchedTokens = p.linked_tokens.filter((lt) =>
                    activeTokenIdSet.has(lt.token_id),
                  );
                  return (
                    <div
                      key={p.page_id}
                      className="flex items-center justify-between gap-2 rounded-lg bg-zinc-900/70 px-2.5 py-1.5"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate font-medium text-zinc-200">{p.page_name}</span>
                          {p.has_active_autopost && (
                            <span className="shrink-0 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                              Đang chạy AutoPost
                            </span>
                          )}
                          {p.can_remove_from_bm && (
                            <span className="shrink-0 rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                              BM: {p.bm_name}
                              {p.bm_ownership_type ? ` (${p.bm_ownership_type === "owned" ? "Owned" : "Client"})` : ""}
                            </span>
                          )}
                        </div>
                        <div className="font-mono text-[10px] text-zinc-500">{p.fb_page_id}</div>
                      </div>
                      <span className="shrink-0 text-[10px] text-zinc-400">
                        Gỡ {matchedTokens.length}/{p.linked_tokens.length} Token
                        {effectiveRemoveFromBm ? (p.can_remove_from_bm ? " + BM" : " (thiếu BM)") : ""}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Warnings */}
            {(preview.warnings.length > 0 ||
              (mode === "meta_and_local" && selectionStats.missingBmPairs > 0) ||
              (mode === "meta_and_local" && selectionStats.exceedsLimit)) && (
              <div className="space-y-1.5 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-200">
                <div className="flex items-center gap-1.5 font-semibold text-amber-300">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  <span>Lưu ý trước khi thực hiện</span>
                </div>
                <ul className="list-disc space-y-1 pl-5 text-[11px]">
                  {mode === "meta_and_local" && selectionStats.exceedsLimit && (
                    <li className="text-rose-200">
                      Số lượt gỡ ({selectionStats.totalPairs}) vượt quá giới hạn an toàn{" "}
                      <strong>{preview.max_pairs_per_job} lượt/job</strong>. Hãy chọn ít Page/Token hơn hoặc chuyển sang{" "}
                      <strong>Chỉ gỡ trên App</strong>.
                    </li>
                  )}
                  {mode === "meta_and_local" && selectionStats.remotePairs === 0 && selectionStats.totalPairs > 0 && (
                    <li className="text-rose-200">
                      Không có liên kết nào kết nối được với <strong>BM Admin Token</strong> để gọi API gỡ trên Meta. Hãy kết nối BM Admin ở tab{" "}
                      <strong>Token → Quản trị BM</strong> hoặc chọn <strong>Chỉ gỡ trên App</strong>.
                    </li>
                  )}
                  {mode === "meta_and_local" &&
                    selectionStats.remotePairs > 0 &&
                    selectionStats.missingBmPairs > 0 && (
                      <li>
                        Có {selectionStats.missingBmPairs} lượt thiếu BM Admin Token (sẽ báo lỗi nhẹ và bỏ qua, không ảnh hưởng {selectionStats.remotePairs} lượt hợp lệ).
                      </li>
                    )}
                  {preview.pages.some((p) => p.has_active_autopost) && (
                    <li>
                      Có Fanpage đang nằm trong chiến dịch Đăng bài tự động đang chạy/chờ.
                    </li>
                  )}
                </ul>
                {mode === "meta_and_local" && selectionStats.missingBmPairs > 0 && onNavigateToTokens && (
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onNavigateToTokens();
                    }}
                    className="mt-1 inline-flex items-center gap-1 rounded-lg border border-amber-400/40 bg-black/25 px-2.5 py-1 text-[11px] font-medium text-amber-100 hover:bg-black/40"
                  >
                    <KeyRound className="h-3 w-3" />
                    Mở tab Token → Quản trị BM
                  </button>
                )}
              </div>
            )}

            {/* Options + Optional Reason */}
            <div className="space-y-2.5">
              <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
                <input
                  type="checkbox"
                  checked={purgeOrphanPages}
                  onChange={(e) => setPurgeOrphanPages(e.target.checked)}
                />
                <span>Dọn sạch Page khỏi bảng Fanpage Analytics nếu đã gỡ hết toàn bộ Token</span>
              </label>

              {mode === "local_only" && (
                <input
                  type="text"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Ghi chú lý do gỡ cục bộ (tùy chọn)..."
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                />
              )}
            </div>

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
                className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white disabled:opacity-45 ${
                  mode === "meta_and_local"
                    ? "bg-rose-600 hover:bg-rose-500"
                    : "bg-indigo-600 hover:bg-indigo-500"
                }`}
              >
                <Unlink2 className="h-3.5 w-3.5" />
                {isSubmitting
                  ? "Đang khởi tạo..."
                  : mode === "meta_and_local"
                    ? effectiveRemoveFromBm
                      ? `Gỡ khỏi Token + BM (${selectionStats.totalMetaOps} lệnh)`
                      : `Gỡ thật trên Meta BM (${selectionStats.remotePairs} lượt)`
                    : `Gỡ cục bộ trên App (${selectionStats.totalPairs} lượt)`}
              </button>
            </div>
          </form>
        ) : null}
      </div>
    </div>
  );
}
