import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Loader2,
  Pencil,
  Square,
  X,
  XCircle,
} from "lucide-react";
import {
  cancelPageRenameJob,
  fetchPageRenameJob,
  startPageRenameJob,
} from "../api";
import type { PageMasterItem, PageRenameJob } from "../types";

interface BulkRenamePagesModalProps {
  pages: PageMasterItem[];
  onClose: () => void;
  onCompleted?: () => void;
}

function parseTemplateInput(raw: string): {
  prefix: string;
  startRaw: string;
  hasNumber: boolean;
} {
  const trimmed = raw.trim();
  const match = trimmed.match(/^(.*?)(\s+)(\d+)$/);
  if (match) {
    return {
      prefix: match[1].trim(),
      startRaw: match[3],
      hasNumber: true,
    };
  }
  const matchTight = trimmed.match(/^(.*\D)(\d+)$/);
  if (matchTight) {
    return {
      prefix: matchTight[1].trim(),
      startRaw: matchTight[2],
      hasNumber: true,
    };
  }
  return { prefix: trimmed, startRaw: "", hasNumber: false };
}

function formatIncrementedName(
  prefix: string,
  useSequence: boolean,
  startRaw: string,
  step: number,
  index: number,
): string {
  const cleanPrefix = prefix.trim();
  if (!useSequence) return cleanPrefix;
  const startDigits = startRaw.replace(/\D/g, "");
  const startNum = startDigits ? parseInt(startDigits, 10) : 1;
  const padLen = startDigits.startsWith("0") && startDigits.length > 1 ? startDigits.length : 0;
  const val = startNum + index * Math.max(1, step);
  const numStr = padLen > 0 ? String(val).padStart(padLen, "0") : String(val);
  return cleanPrefix ? `${cleanPrefix} ${numStr}` : numStr;
}

export function BulkRenamePagesModal({
  pages,
  onClose,
  onCompleted,
}: BulkRenamePagesModalProps) {
  const queryClient = useQueryClient();
  const [orderedPages, setOrderedPages] = useState<PageMasterItem[]>(() => [...pages]);
  const [quickTemplate, setQuickTemplate] = useState<string>("");
  const [prefix, setPrefix] = useState<string>(pages.length === 1 ? pages[0].name : "");
  const [useSequence, setUseSequence] = useState<boolean>(pages.length > 1);
  const [startNumberText, setStartNumberText] = useState<string>("1");
  const [stepText, setStepText] = useState<string>("1");
  const [delayMinText, setDelayMinText] = useState<string>("5");
  const [delayMaxText, setDelayMaxText] = useState<string>("12");

  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [copiedPageId, setCopiedPageId] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const stepVal = Math.max(1, Number(stepText) || 1);

  const handleQuickTemplateChange = (val: string) => {
    setQuickTemplate(val);
    const parsed = parseTemplateInput(val);
    setPrefix(parsed.prefix);
    if (parsed.hasNumber) {
      setUseSequence(true);
      setStartNumberText(parsed.startRaw);
    }
  };

  const previewItems = useMemo(() => {
    return orderedPages.map((p, idx) => ({
      page: p,
      newName: formatIncrementedName(prefix, useSequence, startNumberText, stepVal, idx),
    }));
  }, [orderedPages, prefix, useSequence, startNumberText, stepVal]);

  const invalidReason = useMemo(() => {
    if (orderedPages.length === 0) return "Chưa chọn Fanpage nào.";
    for (const item of previewItems) {
      if (item.newName.trim().length < 2) {
        return "Tên mới phải có ít nhất 2 ký tự.";
      }
      if (item.newName.trim().length > 75) {
        return `Tên '${item.newName}' vượt quá 75 ký tự (giới hạn Facebook).`;
      }
    }
    return null;
  }, [orderedPages.length, previewItems]);

  const jobQuery = useQuery({
    queryKey: ["fb-page-rename-job", activeJobId],
    queryFn: () => fetchPageRenameJob(activeJobId!),
    enabled: activeJobId !== null,
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "pending" || st === "running" ? 1200 : false;
    },
  });

  const job: PageRenameJob | null = jobQuery.data ?? null;
  const isJobRunning = job !== null && (job.status === "pending" || job.status === "running");

  useEffect(() => {
    if (
      job &&
      (job.status === "completed" ||
        job.status === "partial" ||
        job.status === "failed" ||
        job.status === "cancelled")
    ) {
      void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-token-pages"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
      onCompleted?.();
    }
  }, [job?.status, queryClient, onCompleted]);

  const startMutation = useMutation({
    mutationFn: () => {
      const dMin = Math.max(0, Math.min(300, Number(delayMinText) || 0));
      const dMax = Math.max(dMin, Math.min(300, Number(delayMaxText) || dMin));
      const startDigits = startNumberText.replace(/\D/g, "");
      return startPageRenameJob({
        items: previewItems.map((it) => ({
          page_id: it.page.id,
          new_name: it.newName.trim(),
        })),
        template_prefix: prefix.trim() || null,
        start_number: useSequence && startDigits ? parseInt(startDigits, 10) : null,
        step: stepVal,
        delay_min_seconds: dMin,
        delay_max_seconds: dMax,
      });
    },
    onSuccess: (created) => {
      setErrorMsg(null);
      setActiveJobId(created.id);
      queryClient.setQueryData(["fb-page-rename-job", created.id], created);
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: number) => cancelPageRenameJob(jobId),
    onSuccess: (updated) => {
      queryClient.setQueryData(["fb-page-rename-job", updated.id], updated);
    },
  });

  const movePage = (index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= orderedPages.length) return;
    setOrderedPages((prev) => {
      const next = [...prev];
      const tmp = next[index];
      next[index] = next[target];
      next[target] = tmp;
      return next;
    });
  };

  const handleCopyName = async (pageId: number, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPageId(pageId);
      window.setTimeout(() => setCopiedPageId((cur) => (cur === pageId ? null : cur)), 1800);
    } catch {
      // ignore
    }
  };

  const openPageSettingsInApp = (fbPageId: string, pageName: string) => {
    const url = `https://www.facebook.com/settings/?tab=profile&profile_id=${encodeURIComponent(fbPageId)}`;
    if (window.desktopApi) {
      void window.desktopApi.openInAppBrowser(url, {
        title: `Đổi tên Page · ${pageName}`,
        width: 1120,
        height: 780,
      });
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const progressPct =
    job && job.total_pages > 0 ? Math.round((job.processed_pages / job.total_pages) * 100) : 0;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/15 text-indigo-300">
              <Pencil className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white">
                Đổi tên Fanpage ({orderedPages.length} Page đã chọn)
              </h3>
              <p className="text-[11px] text-zinc-400">
                Nhập tên mẫu kèm số bắt đầu (VD: <code className="text-indigo-300">Dramatic Encounters 1361</code>) → tự tăng +1 cho từng Page.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {errorMsg && (
            <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
              {errorMsg}
            </div>
          )}

          {!job ? (
            <>
              {/* Quick Template Input */}
              <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
                <div>
                  <label className="block text-xs font-medium text-zinc-200">
                    Nhập nhanh Tên mẫu (tự tách tên gốc &amp; số bắt đầu)
                  </label>
                  <input
                    type="text"
                    value={quickTemplate}
                    onChange={(e) => handleQuickTemplateChange(e.target.value)}
                    placeholder="VD: Dramatic Encounters 1361"
                    className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                  />
                </div>

                <div className="grid gap-3 sm:grid-cols-12">
                  <div className="sm:col-span-6">
                    <label className="block text-[11px] font-medium text-zinc-400">
                      Phần tên gốc (Prefix)
                    </label>
                    <input
                      type="text"
                      value={prefix}
                      onChange={(e) => setPrefix(e.target.value)}
                      placeholder="Dramatic Encounters"
                      className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                    />
                  </div>

                  <div className="sm:col-span-3">
                    <label className="block text-[11px] font-medium text-zinc-400">
                      Số bắt đầu
                    </label>
                    <input
                      type="text"
                      inputMode="numeric"
                      disabled={!useSequence}
                      value={startNumberText}
                      onChange={(e) => setStartNumberText(e.target.value.replace(/[^\d]/g, ""))}
                      placeholder="1361"
                      className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none disabled:opacity-40"
                    />
                  </div>

                  <div className="sm:col-span-3">
                    <label className="block text-[11px] font-medium text-zinc-400">
                      Bước tăng
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={1000}
                      disabled={!useSequence}
                      value={stepText}
                      onChange={(e) => setStepText(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none disabled:opacity-40"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
                    <input
                      type="checkbox"
                      checked={useSequence}
                      onChange={(e) => setUseSequence(e.target.checked)}
                      className="h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-indigo-500"
                    />
                    Tự động gắn số tăng dần (+{stepVal} cho mỗi Page tiếp theo)
                  </label>

                  <div className="flex items-center gap-2 text-[11px] text-zinc-400">
                    <span>Nghỉ giữa 2 Page:</span>
                    <input
                      type="number"
                      min={0}
                      max={300}
                      value={delayMinText}
                      onChange={(e) => setDelayMinText(e.target.value)}
                      className="w-14 rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-center font-mono text-xs text-white"
                    />
                    <span>–</span>
                    <input
                      type="number"
                      min={0}
                      max={300}
                      value={delayMaxText}
                      onChange={(e) => setDelayMaxText(e.target.value)}
                      className="w-14 rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-center font-mono text-xs text-white"
                    />
                    <span>giây</span>
                  </div>
                </div>
              </div>

              {/* Meta API Notice */}
              <div className="flex items-start gap-2 rounded-xl border border-amber-500/25 bg-amber-500/10 px-3.5 py-2.5 text-[11px] text-amber-200/90">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <span>
                  Hệ thống gọi Meta Graph API bằng Page Access Token (có bảo vệ tốc độ &amp; không khóa Token nếu Meta từ chối đổi tên Page). Với Page bị Meta hạn chế đổi tên qua API, bạn có thể bấm nút <strong>Mở cài đặt Page</strong> + <strong>Copy tên mới</strong> ngay trong bảng kết quả.
                </span>
              </div>

              {/* Live Preview Table */}
              <div className="overflow-hidden rounded-xl border border-zinc-800">
                <div className="flex items-center justify-between border-b border-zinc-800 bg-zinc-950/70 px-3.5 py-2 text-[11px] font-medium text-zinc-400">
                  <span>Xem trước danh sách đổi tên ({previewItems.length} Page)</span>
                  {orderedPages.length > 1 && (
                    <span className="text-[10px] text-zinc-500">
                      Dùng mũi tên ▲▼ để đổi thứ tự đánh số
                    </span>
                  )}
                </div>
                <div className="max-h-[280px] overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-zinc-800/80 bg-zinc-950/40 text-[11px] text-zinc-500">
                      <tr>
                        <th className="w-10 px-3 py-2">#</th>
                        <th className="px-3 py-2">Tên hiện tại</th>
                        <th className="w-6 px-1 py-2" />
                        <th className="px-3 py-2">Tên mới sẽ đổi</th>
                        {orderedPages.length > 1 && <th className="w-16 px-3 py-2 text-right">Thứ tự</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-800/60">
                      {previewItems.map((it, idx) => (
                        <tr key={it.page.id} className="hover:bg-zinc-800/40">
                          <td className="px-3 py-2 font-mono text-[11px] text-zinc-500">{idx + 1}</td>
                          <td className="px-3 py-2">
                            <div className="max-w-[210px] truncate text-zinc-300" title={it.page.name}>
                              {it.page.name}
                            </div>
                            <div className="font-mono text-[10px] text-zinc-500">
                              {it.page.fb_page_id}
                            </div>
                          </td>
                          <td className="px-1 py-2 text-zinc-500">
                            <ArrowRight className="h-3.5 w-3.5" />
                          </td>
                          <td className="px-3 py-2 font-semibold text-emerald-300">
                            {it.newName || <span className="text-rose-400">(Trống)</span>}
                          </td>
                          {orderedPages.length > 1 && (
                            <td className="px-3 py-2 text-right">
                              <div className="inline-flex items-center gap-0.5">
                                <button
                                  type="button"
                                  disabled={idx === 0}
                                  onClick={() => movePage(idx, -1)}
                                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-25"
                                >
                                  <ArrowUp className="h-3 w-3" />
                                </button>
                                <button
                                  type="button"
                                  disabled={idx === orderedPages.length - 1}
                                  onClick={() => movePage(idx, 1)}
                                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white disabled:opacity-25"
                                >
                                  <ArrowDown className="h-3 w-3" />
                                </button>
                              </div>
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            /* Live Job Progress & Results */
            <div className="space-y-4">
              <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold text-white">
                    {isJobRunning ? (
                      <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                    ) : job.status === "completed" ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-amber-400" />
                    )}
                    <span>
                      {isJobRunning
                        ? `Đang đổi tên (${job.processed_pages}/${job.total_pages})...`
                        : job.status === "completed"
                          ? `Hoàn thành đổi tên ${job.succeeded_pages}/${job.total_pages} Fanpage`
                          : job.status === "cancelled"
                            ? `Đã hủy tiến trình (${job.succeeded_pages} thành công, ${job.failed_pages} lỗi)`
                            : `Kết thúc (${job.succeeded_pages} thành công · ${job.failed_pages} lỗi · ${job.skipped_pages} bỏ qua)`}
                    </span>
                  </div>
                  <span className="font-mono text-xs font-bold text-indigo-300">{progressPct}%</span>
                </div>

                {job.current_page_name && isJobRunning && (
                  <div className="mt-1.5 text-[11px] text-zinc-400">
                    Đang xử lý: <strong className="text-zinc-200">{job.current_page_name}</strong>
                  </div>
                )}

                <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      job.status === "failed"
                        ? "bg-rose-500"
                        : job.status === "completed"
                          ? "bg-emerald-500"
                          : "bg-indigo-500"
                    }`}
                    style={{ width: `${progressPct}%` }}
                  />
                </div>

                {job.error_summary && (
                  <div className="mt-2 text-[11px] text-rose-300">{job.error_summary}</div>
                )}
              </div>

              <div className="max-h-[320px] overflow-y-auto rounded-xl border border-zinc-800">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-zinc-800 bg-zinc-950/70 text-[11px] text-zinc-500">
                    <tr>
                      <th className="px-3 py-2">Fanpage</th>
                      <th className="px-3 py-2">Tên mới</th>
                      <th className="px-3 py-2">Trạng thái</th>
                      <th className="px-3 py-2 text-right">Hỗ trợ nhanh</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/60">
                    {job.results.map((r) => (
                      <tr key={r.page_id} className="hover:bg-zinc-900/60">
                        <td className="px-3 py-2.5">
                          <div className="font-medium text-zinc-200">{r.old_name}</div>
                          <div className="font-mono text-[10px] text-zinc-500">{r.fb_page_id}</div>
                        </td>
                        <td className="px-3 py-2.5 font-semibold text-white">{r.new_name}</td>
                        <td className="max-w-[260px] px-3 py-2.5">
                          {r.status === "succeeded" ? (
                            <span className="inline-flex items-center gap-1 text-emerald-300">
                              <CheckCircle2 className="h-3.5 w-3.5" /> Đã đổi thành công
                            </span>
                          ) : r.status === "running" ? (
                            <span className="inline-flex items-center gap-1 text-indigo-300">
                              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Đang gửi Meta...
                            </span>
                          ) : r.status === "failed" ? (
                            <div className="space-y-0.5">
                              <span className="inline-flex items-center gap-1 font-medium text-rose-300">
                                <XCircle className="h-3.5 w-3.5 shrink-0" /> Thất bại
                              </span>
                              {r.error_message && (
                                <div className="text-[10px] leading-snug text-rose-200/85">
                                  {r.error_message}
                                </div>
                              )}
                            </div>
                          ) : r.status === "skipped" ? (
                            <span className="text-amber-300">{r.error_message || "Bỏ qua"}</span>
                          ) : (
                            <span className="text-zinc-500">Chờ...</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          {r.status === "failed" && (
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => void handleCopyName(r.page_id, r.new_name)}
                                className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-800 px-2 py-1 text-[10px] text-zinc-200 hover:bg-zinc-700"
                              >
                                {copiedPageId === r.page_id ? (
                                  <Check className="h-3 w-3 text-emerald-400" />
                                ) : (
                                  <Copy className="h-3 w-3" />
                                )}
                                Copy tên
                              </button>
                              <button
                                type="button"
                                onClick={() => openPageSettingsInApp(r.fb_page_id, r.old_name)}
                                className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[10px] text-indigo-200 hover:bg-indigo-500/25"
                              >
                                <ExternalLink className="h-3 w-3" />
                                Mở cài đặt Page
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-zinc-800 px-5 py-3.5">
          <div className="text-[11px] text-zinc-500">
            {!job && invalidReason && <span className="text-amber-300">{invalidReason}</span>}
          </div>
          <div className="flex items-center gap-2">
            {isJobRunning && job ? (
              <button
                type="button"
                disabled={cancelMutation.isPending}
                onClick={() => cancelMutation.mutate(job.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/50 bg-rose-500/15 px-3.5 py-2 text-xs font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
              >
                <Square className="h-3 w-3 fill-current" />
                Hủy tiến trình
              </button>
            ) : !job ? (
              <>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-zinc-700 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Đóng
                </button>
                <button
                  type="button"
                  disabled={Boolean(invalidReason) || startMutation.isPending}
                  onClick={() => startMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {startMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Pencil className="h-3.5 w-3.5" />
                  )}
                  Bắt đầu đổi tên ({orderedPages.length} Page)
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
              >
                Đóng
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
