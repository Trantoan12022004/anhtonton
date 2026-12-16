import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Loader2, RotateCcw, ShieldCheck, Trash2, X } from "lucide-react";
import { previewRefreshPages } from "../api";
import type { PageRefreshExecutePayload, PageRefreshPace } from "../types";

interface PageRefreshModalProps {
  pageIds: number[];
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: PageRefreshExecutePayload) => void;
}

function formatDurationEstimate(seconds: number): string {
  if (seconds <= 0) return "< 5 giây";
  if (seconds < 60) return `~${seconds} giây`;
  const mins = Math.floor(seconds / 60);
  const rem = seconds % 60;
  return rem > 0 ? `~${mins} phút ${rem} giây` : `~${mins} phút`;
}

export function PageRefreshModal({
  pageIds,
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: PageRefreshModalProps) {
  const [pacePreset, setPacePreset] = useState<PageRefreshPace>("safe");
  const [clearCooldownLock, setClearCooldownLock] = useState<boolean>(true);
  const [removeLocalIfMissing, setRemoveLocalIfMissing] = useState<boolean>(true);
  const [resetAvatarFlag, setResetAvatarFlag] = useState<boolean>(false);
  const [releaseContentOwnership, setReleaseContentOwnership] = useState<boolean>(false);

  const previewQuery = useQuery({
    queryKey: ["analytics-refresh-preview", pageIds],
    queryFn: () => previewRefreshPages(pageIds),
  });

  const preview = previewQuery.data;
  const estSeconds =
    pacePreset === "ultra_safe"
      ? preview?.estimated_seconds_ultra_safe ?? 0
      : preview?.estimated_seconds_safe ?? 0;

  const handleConfirm = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit({
      page_ids: pageIds,
      pace_preset: pacePreset,
      clear_cooldown_lock: clearCooldownLock,
      remove_local_if_missing_on_fb: removeLocalIfMissing,
      reset_avatar_flag: resetAvatarFlag,
      release_content_ownership: releaseContentOwnership,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col rounded-2xl border border-zinc-800 bg-zinc-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-500/15 text-amber-300">
              <RotateCcw className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                Làm mới Fanpage hàng loạt (Xóa toàn bộ Reels)
              </h2>
              <p className="text-xs text-zinc-400">
                Xóa sạch Reels trên Facebook theo nhịp chống spam, xoay vòng Token &amp; đưa chỉ số Page về 0.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleConfirm} className="flex-1 space-y-4 overflow-y-auto px-6 py-4">
          {previewQuery.isLoading ? (
            <div className="flex items-center justify-center py-10 text-xs text-zinc-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang kiểm tra danh sách Reels của {pageIds.length} Fanpage...
            </div>
          ) : previewQuery.isError ? (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {(previewQuery.error as Error).message}
            </div>
          ) : preview ? (
            <>
              {/* Summary Strip */}
              <div className="grid grid-cols-3 gap-2.5">
                <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-3">
                  <div className="text-[11px] text-zinc-400">Fanpage sẽ làm mới</div>
                  <div className="mt-0.5 text-lg font-bold text-white">
                    {preview.eligible_pages}
                    <span className="ml-1 text-xs font-normal text-zinc-500">
                      / {preview.total_pages}
                    </span>
                  </div>
                </div>
                <div className="rounded-xl border border-amber-500/25 bg-amber-950/20 p-3">
                  <div className="text-[11px] text-amber-300/90">Tổng Reels sẽ xóa trên FB</div>
                  <div className="mt-0.5 text-lg font-bold text-amber-200">
                    {preview.total_reels_to_delete}
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-500/25 bg-emerald-950/20 p-3">
                  <div className="text-[11px] text-emerald-300/90">Thời gian dự kiến</div>
                  <div className="mt-0.5 text-sm font-semibold text-emerald-200">
                    {formatDurationEstimate(estSeconds)}
                  </div>
                </div>
              </div>

              {preview.warnings.length > 0 && (
                <div className="space-y-1 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  {preview.warnings.map((w, idx) => (
                    <div key={idx} className="flex items-start gap-2">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              {/* Pace preset */}
              <div className="space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-200">
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                  Nhịp xóa chống spam (Chạy ngầm, có nút Dừng khẩn cấp)
                </div>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => setPacePreset("safe")}
                    className={`rounded-xl border p-3 text-left transition ${
                      pacePreset === "safe"
                        ? "border-emerald-500 bg-emerald-500/15 text-white"
                        : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex items-center justify-between text-xs font-semibold">
                      <span>An toàn chuẩn</span>
                      <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300">
                        Khuyên dùng
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-zinc-400">
                      Nghỉ 2.5–5s/bài · Nghỉ 20–35s mỗi 15 bài · Tự xoay vòng Token &amp; dừng sớm nếu Meta báo Rate Limit.
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setPacePreset("ultra_safe")}
                    className={`rounded-xl border p-3 text-left transition ${
                      pacePreset === "ultra_safe"
                        ? "border-indigo-500 bg-indigo-500/15 text-white"
                        : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <div className="text-xs font-semibold">Siêu an toàn (BM nhạy cảm)</div>
                    <p className="mt-1 text-[11px] text-zinc-400">
                      Nghỉ 5–9s/bài · Nghỉ 30–50s mỗi 10 bài · Phù hợp khi xóa lượng lớn bài trên 1 Token.
                    </p>
                  </button>
                </div>
              </div>

              {/* Reset Options */}
              <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5 text-xs">
                <div className="font-semibold text-zinc-200">Tùy chọn reset trạng thái sau khi xóa sạch Reels</div>

                <label className="flex cursor-pointer items-start gap-2.5 text-zinc-300">
                  <input
                    type="checkbox"
                    checked={clearCooldownLock}
                    onChange={(e) => setClearCooldownLock(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-emerald-500"
                  />
                  <span>
                    <strong className="text-white">Mở khóa nghỉ giãn cách (cooldown) &amp; khóa lỗi đăng bài</strong>
                    <span className="block text-[11px] text-zinc-400">
                      Đưa Page về trạng thái Sẵn sàng ngay để có thể đăng bài mới từ đầu.
                    </span>
                  </span>
                </label>

                <label className="flex cursor-pointer items-start gap-2.5 text-zinc-300">
                  <input
                    type="checkbox"
                    checked={removeLocalIfMissing}
                    onChange={(e) => setRemoveLocalIfMissing(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-emerald-500"
                  />
                  <span>
                    <strong className="text-white">Dọn sạch dữ liệu cục bộ nếu bài đã bị xóa sẵn trên Facebook</strong>
                    <span className="block text-[11px] text-zinc-400">
                      Nếu Meta trả về mã không tìm thấy bài (#100/33), vẫn xóa khỏi danh sách cục bộ và tính lại KPI về 0.
                    </span>
                  </span>
                </label>

                <label className="flex cursor-pointer items-start gap-2.5 text-zinc-300">
                  <input
                    type="checkbox"
                    checked={resetAvatarFlag}
                    onChange={(e) => setResetAvatarFlag(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-indigo-500"
                  />
                  <span>
                    <strong className="text-white">Reset cờ tự đổi Avatar bài đầu tiên</strong>
                    <span className="block text-[11px] text-zinc-400">
                      Lần đăng mới tiếp theo lên Page này sẽ tự cắt frame preview của video mới để đổi lại ảnh đại diện Page.
                    </span>
                  </span>
                </label>

                <label className="flex cursor-pointer items-start gap-2.5 text-zinc-300">
                  <input
                    type="checkbox"
                    checked={releaseContentOwnership}
                    onChange={(e) => setReleaseContentOwnership(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-amber-500"
                  />
                  <span>
                    <strong className="text-white">Giải phóng video cũ của Page về kho 'Sẵn sàng'</strong>
                    <span className="block text-[11px] text-zinc-400">
                      Gỡ quyền sở hữu (1 Video = 1 Page) cho các video đã đăng trên Page bị xóa này để có thể dùng lại ở chiến dịch mới.
                    </span>
                  </span>
                </label>
              </div>

              {/* Pages Preview Table */}
              <div className="max-h-48 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-950/60">
                <table className="w-full text-left text-[11px]">
                  <thead className="sticky top-0 border-b border-zinc-800 bg-zinc-900 text-zinc-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Fanpage</th>
                      <th className="px-3 py-2 font-medium">Reels</th>
                      <th className="px-3 py-2 font-medium">Views</th>
                      <th className="px-3 py-2 font-medium">Token khả dụng</th>
                      <th className="px-3 py-2 font-medium">Trạng thái</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/60">
                    {preview.pages.map((p) => (
                      <tr key={p.page_id} className={p.eligible ? "" : "opacity-60"}>
                        <td className="px-3 py-2 font-medium text-zinc-100">{p.page_name}</td>
                        <td className="px-3 py-2 text-amber-300">{p.reels_count}</td>
                        <td className="px-3 py-2 text-zinc-300">{p.total_reel_views}</td>
                        <td className="px-3 py-2 text-zinc-400">
                          {p.token_names.length > 0 ? p.token_names.join(", ") : "—"}
                        </td>
                        <td className="px-3 py-2">
                          {p.eligible ? (
                            <span className="text-emerald-400">Sẵn sàng</span>
                          ) : (
                            <span className="text-rose-300">{p.skip_reason || "Bỏ qua"}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : null}

          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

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
              disabled={isSubmitting || previewQuery.isLoading || !preview || preview.eligible_pages === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {isSubmitting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 className="h-3.5 w-3.5" />
              )}
              Bắt đầu Làm mới ({preview?.eligible_pages ?? 0} Page · {preview?.total_reels_to_delete ?? 0} Reels)
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
