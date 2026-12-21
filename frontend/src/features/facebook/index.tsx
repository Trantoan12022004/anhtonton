import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Building2,
  CheckCircle2,
  History,
  KeyRound,
  Layers,
  Lock,
  Plus,
  RotateCcw,
  Search,
  ShieldCheck,
  UserPlus,
} from "lucide-react";
import {
  cancelAssignPagesJob,
  createToken,
  deleteToken,
  fetchLatestAssignJob,
  fetchTokens,
  lockToken,
  promoteTokenAsPrimary,
  resetTokenDailyUsage,
  startAssignPagesJob,
  syncToken,
  unlockToken,
  verifyToken,
  verifyTokensBatch,
} from "./api";
import { AddTokenModal } from "./components/AddTokenModal";
import { AssignJobBanner } from "./components/AssignJobBanner";
import { AssignPagesModal } from "./components/AssignPagesModal";
import { BmAdminTab } from "./components/BmAdminTab";
import { PagesOverviewTab } from "./components/PagesOverviewTab";
import { TokenCard } from "./components/TokenCard";
import { TokenErrorLogsTab } from "./components/TokenErrorLogsTab";
import { VerifyModal, type VerifyTarget } from "./components/VerifyModal";
import type {
  FbTokenItem,
  TokenBatchVerifyPayload,
  TokenBatchVerifyResponse,
  TokenVerifyPayload,
  TokenVerifyResponse,
} from "./types";

type ActiveTab = "tokens" | "pages" | "bm_admin" | "error_logs";
type TokenFilter = "all" | "active" | "locked";

export function FacebookPagesModule() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<ActiveTab>("tokens");
  const [filter, setFilter] = useState<TokenFilter>("all");
  const [search, setSearch] = useState("");
  const [selectedTokenIds, setSelectedTokenIds] = useState<number[]>([]);
  const [banner, setBanner] = useState<{ tone: "ok" | "warn" | "error"; text: string } | null>(
    null,
  );

  // Modals
  const [addTokenOpen, setAddTokenOpen] = useState(false);
  const [assignModalCfg, setAssignModalCfg] = useState<{
    initialFbPageIds?: string[];
    initialTokenIds?: number[];
    bmId?: number;
  } | null>(null);
  const [dismissedAssignJobId, setDismissedAssignJobId] = useState<number | null>(null);
  const [verifyTarget, setVerifyTarget] = useState<VerifyTarget | null>(null);
  const [singleVerifyResult, setSingleVerifyResult] = useState<TokenVerifyResponse | null>(null);
  const [batchVerifyResult, setBatchVerifyResult] = useState<TokenBatchVerifyResponse | null>(null);
  const [syncingTokenId, setSyncingTokenId] = useState<number | null>(null);
  const [promotingTokenId, setPromotingTokenId] = useState<number | null>(null);
  const [resettingDailyTokenId, setResettingDailyTokenId] = useState<number | null>(null);

  const tokensQuery = useQuery({
    queryKey: ["fb-tokens", filter, search],
    queryFn: () =>
      fetchTokens({
        lockedFilter: filter === "all" ? null : filter,
        search,
      }),
  });

  const allTokensQuery = useQuery({
    queryKey: ["fb-tokens-count"],
    queryFn: () => fetchTokens(),
  });

  const latestAssignJobQuery = useQuery({
    queryKey: ["fb-latest-assign-job"],
    queryFn: fetchLatestAssignJob,
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && (job.status === "pending" || job.status === "running") ? 2000 : false;
    },
  });

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["fb-tokens"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-tokens-count"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-token-pages"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-assign-catalog"] });
    void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-page-groups"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-top-reels"] });
  };

  const prevAssignStatusRef = useRef<string | null>(null);
  useEffect(() => {
    const job = latestAssignJobQuery.data;
    const cur = job?.status ?? null;
    if (
      prevAssignStatusRef.current &&
      (prevAssignStatusRef.current === "running" || prevAssignStatusRef.current === "pending") &&
      (cur === "completed" || cur === "failed" || cur === "cancelled")
    ) {
      invalidateAll();
    }
    prevAssignStatusRef.current = cur;
  }, [latestAssignJobQuery.data?.status, latestAssignJobQuery.data?.id]);

  const assignPagesMutation = useMutation({
    mutationFn: startAssignPagesJob,
    onSuccess: (job) => {
      setAssignModalCfg(null);
      setDismissedAssignJobId(null);
      setBanner({
        tone: "ok",
        text: `Đã bắt đầu thêm Page vào Token (${job.total_items} lượt) trên Meta BM theo nhịp chống spam.`,
      });
      void queryClient.invalidateQueries({ queryKey: ["fb-latest-assign-job"] });
    },
  });

  const cancelAssignMutation = useMutation({
    mutationFn: cancelAssignPagesJob,
    onSuccess: () => {
      setBanner({ tone: "warn", text: "Đã gửi lệnh dừng khẩn cấp tiến trình thêm Page vào Token." });
      void queryClient.invalidateQueries({ queryKey: ["fb-latest-assign-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const latestAssignJob = latestAssignJobQuery.data;
  const isAssignRunning = Boolean(
    latestAssignJob && (latestAssignJob.status === "pending" || latestAssignJob.status === "running"),
  );
  const showAssignBanner = Boolean(
    latestAssignJob &&
      (isAssignRunning || latestAssignJob.id !== dismissedAssignJobId) &&
      (isAssignRunning || latestAssignJob.processed_items > 0 || latestAssignJob.error_summary),
  );

  const addTokenMutation = useMutation({
    mutationFn: createToken,
    onSuccess: (res) => {
      setAddTokenOpen(false);
      setBanner({
        tone: res.warning ? "warn" : "ok",
        text:
          res.warning ??
          `Đã thêm '${res.token.name}' và tự động quét ${res.synced_page_count} Fanpage.`,
      });
      invalidateAll();
    },
  });

  const deleteTokenMutation = useMutation({
    mutationFn: deleteToken,
    onSuccess: (_data, tokenId) => {
      setSelectedTokenIds((prev) => prev.filter((id) => id !== tokenId));
      invalidateAll();
    },
  });

  const promotePrimaryMutation = useMutation({
    mutationFn: async (tokenId: number) => {
      setPromotingTokenId(tokenId);
      try {
        return await promoteTokenAsPrimary(tokenId);
      } finally {
        setPromotingTokenId(null);
      }
    },
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      invalidateAll();
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const syncTokenMutation = useMutation({
    mutationFn: async (tokenId: number) => {
      setSyncingTokenId(tokenId);
      try {
        return await syncToken(tokenId);
      } finally {
        setSyncingTokenId(null);
      }
    },
    onSuccess: (res) => {
      if (res.success) {
        setBanner({
          tone: res.warning ? "warn" : "ok",
          text:
            res.warning ??
            `Đã quét lại '${res.token.name}': ${res.synced_page_count} Page (+${res.added_page_count} mới, -${res.removed_page_count} gỡ).`,
        });
      } else {
        setBanner({
          tone: "error",
          text: `Token '${res.token.name}' bị lỗi khi quét và đã tự động khóa: ${res.error ?? ""}`,
        });
      }
      void queryClient.invalidateQueries({ queryKey: ["fb-token-pages", res.token.id] });
      invalidateAll();
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const lockMutation = useMutation({
    mutationFn: (tokenId: number) => lockToken(tokenId, "Khóa thủ công từ màn hình quản lý."),
    onSuccess: (tok) => {
      setBanner({ tone: "warn", text: `Đã khóa thủ công Token '${tok.name}'.` });
      invalidateAll();
    },
  });

  const unlockOnlyMutation = useMutation({
    mutationFn: (tokenId: number) => unlockToken(tokenId, { verify_after_unlock: false }),
    onSuccess: (res) => {
      setBanner({
        tone: "ok",
        text: `Đã mở khóa Token '${res.token.name}'. Bạn có thể bấm Kiểm tra hoặc Quét Page lại.`,
      });
      invalidateAll();
    },
  });

  const resetDailyUsageMutation = useMutation({
    mutationFn: async (tokenId?: number | null) => {
      setResettingDailyTokenId(tokenId ?? -1);
      try {
        return await resetTokenDailyUsage(tokenId);
      } finally {
        setResettingDailyTokenId(null);
      }
    },
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      invalidateAll();
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const singleVerifyMutation = useMutation({
    mutationFn: async ({
      tokenId,
      payload,
      unlockFirst,
    }: {
      tokenId: number;
      payload: TokenVerifyPayload;
      unlockFirst: boolean;
    }) => {
      if (unlockFirst) {
        const res = await unlockToken(tokenId, {
          verify_after_unlock: true,
          ...payload,
        });
        return res.verify_result!;
      }
      return verifyToken(tokenId, payload);
    },
    onSuccess: (res) => {
      setSingleVerifyResult(res);
      invalidateAll();
    },
  });

  const batchVerifyMutation = useMutation({
    mutationFn: (payload: TokenBatchVerifyPayload) => verifyTokensBatch(payload),
    onSuccess: (res) => {
      setBatchVerifyResult(res);
      invalidateAll();
    },
  });

  const tokens = tokensQuery.data ?? [];
  const allTokens = allTokensQuery.data ?? [];

  const totalTokenCount = allTokens.length;
  const lockedCount = useMemo(() => allTokens.filter((t) => t.is_locked).length, [allTokens]);
  const activeCount = totalTokenCount - lockedCount;

  const visibleTokenIds = useMemo(() => tokens.map((t) => t.id), [tokens]);
  const allVisibleSelected =
    visibleTokenIds.length > 0 && visibleTokenIds.every((id) => selectedTokenIds.includes(id));

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedTokenIds((prev) => prev.filter((id) => !visibleTokenIds.includes(id)));
    } else {
      setSelectedTokenIds((prev) => Array.from(new Set([...prev, ...visibleTokenIds])));
    }
  };

  const toggleSelectOne = (id: number) => {
    setSelectedTokenIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const openVerifySingle = (token: FbTokenItem, unlockFirst = false) => {
    setSingleVerifyResult(null);
    setBatchVerifyResult(null);
    singleVerifyMutation.reset();
    batchVerifyMutation.reset();
    setVerifyTarget({ kind: "single", token, unlockFirst });
  };

  const openVerifyBatch = (title: string, opts: { tokenIds?: number[] }) => {
    setSingleVerifyResult(null);
    setBatchVerifyResult(null);
    singleVerifyMutation.reset();
    batchVerifyMutation.reset();
    setVerifyTarget({ kind: "batch", title, ...opts });
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Facebook Pages &amp; System User Token
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Quản lý Token trực tiếp không cần chia nhóm · Hỗ trợ Token Chính (#1) và tự động chuyển sang Dự phòng (#2, #3) khi lỗi hoặc bị khóa.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              assignPagesMutation.reset();
              setAssignModalCfg({});
            }}
            className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3.5 py-2 text-sm font-medium text-emerald-200 hover:bg-emerald-500/25"
          >
            <UserPlus className="h-4 w-4" />
            Thêm Page vào Token
          </button>
          <button
            type="button"
            onClick={() => {
              addTokenMutation.reset();
              setAddTokenOpen(true);
            }}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            Thêm System User Token
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-2 border-b border-zinc-800">
        <button
          type="button"
          onClick={() => setActiveTab("tokens")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
            activeTab === "tokens"
              ? "border-indigo-500 text-indigo-300"
              : "border-transparent text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <KeyRound className="h-4 w-4" />
          System User Token ({totalTokenCount})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("pages")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
            activeTab === "pages"
              ? "border-indigo-500 text-indigo-300"
              : "border-transparent text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <Layers className="h-4 w-4" />
          Tổng quan Fanpage (Chính &amp; Dự phòng)
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("bm_admin")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
            activeTab === "bm_admin"
              ? "border-emerald-500 text-emerald-300"
              : "border-transparent text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <Building2 className="h-4 w-4" />
          Quản trị BM (Admin)
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("error_logs")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
            activeTab === "error_logs"
              ? "border-rose-500 text-rose-300"
              : "border-transparent text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <History className="h-4 w-4" />
          Lịch sử lỗi &amp; Page đã xóa
        </button>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : banner.tone === "warn"
                ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
                : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-current opacity-70 hover:opacity-100"
          >
            Đóng
          </button>
        </div>
      )}

      {showAssignBanner && latestAssignJob && (
        <AssignJobBanner
          job={latestAssignJob}
          isCancelling={cancelAssignMutation.isPending}
          onCancel={(jobId) => cancelAssignMutation.mutate(jobId)}
          onDismiss={(jobId) => setDismissedAssignJobId(jobId)}
        />
      )}

      {activeTab === "pages" ? (
        <PagesOverviewTab
          onOpenAssignPages={(fbPageIds) => {
            assignPagesMutation.reset();
            setAssignModalCfg({ initialFbPageIds: fbPageIds });
          }}
          onNavigateToBmAdmin={() => setActiveTab("bm_admin")}
        />
      ) : activeTab === "error_logs" ? (
        <TokenErrorLogsTab tokens={allTokens} />
      ) : activeTab === "bm_admin" ? (
        <BmAdminTab
          onAssignPagesToToken={(fbPageIds, bmId) => {
            assignPagesMutation.reset();
            setAssignModalCfg({ initialFbPageIds: fbPageIds, bmId });
          }}
          onAutoProvisionCompleted={(res) => {
            if (res.assign_job) {
              setDismissedAssignJobId(null);
            }
            const warnSuffix = res.warnings.length > 0 ? ` Lưu ý: ${res.warnings[0]}` : "";
            setBanner({
              tone: res.warnings.length > 0 ? "warn" : "ok",
              text: `${res.message}${warnSuffix}`,
            });
            void queryClient.invalidateQueries({ queryKey: ["fb-tokens"] });
            void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
            void queryClient.invalidateQueries({ queryKey: ["fb-assign-job-latest"] });
            void queryClient.invalidateQueries({ queryKey: ["fb-assign-catalog"] });
          }}
        />
      ) : (
        <div className="space-y-4">
          {/* Quick Status Filter Pills & Search / Batch Verify Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <label className="mr-1 flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAllVisible}
                  className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-indigo-600"
                />
                <span>Chọn tất cả ({tokens.length})</span>
              </label>

              <div className="flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-950 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setFilter("all")}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    filter === "all"
                      ? "bg-indigo-600 text-white"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  Tất cả ({totalTokenCount})
                </button>
                <button
                  type="button"
                  onClick={() => setFilter("active")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    filter === "active"
                      ? "bg-emerald-600 text-white"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <CheckCircle2 className="h-3 w-3" />
                  Hoạt động ({activeCount})
                </button>
                <button
                  type="button"
                  onClick={() => setFilter("locked")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    filter === "locked"
                      ? "bg-rose-600 text-white"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Lock className="h-3 w-3" />
                  Đang khóa ({lockedCount})
                </button>
              </div>

              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Tìm tên Token, App, System User..."
                  className="w-56 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="flex items-center gap-2">
              {allTokens.some((t) => t.used_today) && (
                <button
                  type="button"
                  disabled={resetDailyUsageMutation.isPending}
                  onClick={() => resetDailyUsageMutation.mutate(null)}
                  title="Reset cờ 'Đã dùng hôm nay (GMT+7)' cho tất cả Token đã chạy hôm nay"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-40"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Reset lượt hôm nay ({allTokens.filter((t) => t.used_today).length})
                </button>
              )}

              {selectedTokenIds.length > 0 && (
                <button
                  type="button"
                  onClick={() =>
                    openVerifyBatch(`${selectedTokenIds.length} Token đã chọn`, {
                      tokenIds: selectedTokenIds,
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Kiểm tra {selectedTokenIds.length} Token đã chọn
                </button>
              )}

              <button
                type="button"
                disabled={tokens.length === 0}
                onClick={() =>
                  openVerifyBatch("Toàn bộ Token hiện tại", { tokenIds: visibleTokenIds })
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-40"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                Kiểm tra hàng loạt
              </button>
            </div>
          </div>

          {/* Token Cards List */}
          {tokensQuery.isLoading ? (
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-8 text-center text-sm text-zinc-400">
              Đang tải danh sách Token...
            </div>
          ) : tokens.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-800 bg-zinc-900/30 p-10 text-center">
              <KeyRound className="mx-auto h-8 w-8 text-zinc-600" />
              <div className="mt-3 text-sm font-medium text-zinc-200">
                Chưa có System User Token nào trong mục này
              </div>
              <p className="mt-1 text-xs text-zinc-500">
                Bấm &ldquo;Thêm System User Token&rdquo; để dán mã tạo từ Meta BM và tự động quét Fanpage.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {tokens.map((tok) => (
                <TokenCard
                  key={tok.id}
                  token={tok}
                  selected={selectedTokenIds.includes(tok.id)}
                  onToggleSelect={toggleSelectOne}
                  onPromotePrimary={(tokenId) => promotePrimaryMutation.mutate(tokenId)}
                  onSync={(tokenId) => syncTokenMutation.mutate(tokenId)}
                  onOpenAssignPages={(tokenId) => {
                    assignPagesMutation.reset();
                    setAssignModalCfg({ initialTokenIds: [tokenId] });
                  }}
                  onOpenVerify={openVerifySingle}
                  onLock={(tokenId) => lockMutation.mutate(tokenId)}
                  onUnlockOnly={(tokenId) => unlockOnlyMutation.mutate(tokenId)}
                  onResetDailyUsage={(tokenId) => resetDailyUsageMutation.mutate(tokenId)}
                  onDelete={(token) => {
                    if (
                      window.confirm(
                        `Xóa Token '${token.name}' khỏi hệ thống? Các Fanpage chỉ thuộc Token này cũng sẽ được dọn dẹp.`,
                      )
                    ) {
                      deleteTokenMutation.mutate(token.id);
                    }
                  }}
                  isSyncing={syncingTokenId === tok.id}
                  isPromoting={promotingTokenId === tok.id}
                  isResettingDaily={resettingDailyTokenId === tok.id}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Modals */}
      {assignModalCfg && (
        <AssignPagesModal
          initialFbPageIds={assignModalCfg.initialFbPageIds}
          initialTokenIds={assignModalCfg.initialTokenIds}
          bmId={assignModalCfg.bmId}
          isSubmitting={assignPagesMutation.isPending}
          error={assignPagesMutation.error ? (assignPagesMutation.error as Error).message : null}
          onClose={() => setAssignModalCfg(null)}
          onNavigateToBmAdmin={() => setActiveTab("bm_admin")}
          onConfirm={(payload) => assignPagesMutation.mutate(payload)}
        />
      )}

      {addTokenOpen && (
        <AddTokenModal
          isSubmitting={addTokenMutation.isPending}
          error={addTokenMutation.error?.message ?? null}
          onClose={() => setAddTokenOpen(false)}
          onSubmit={(payload) => addTokenMutation.mutate(payload)}
        />
      )}

      {verifyTarget && (
        <VerifyModal
          target={verifyTarget}
          isRunning={singleVerifyMutation.isPending || batchVerifyMutation.isPending}
          error={
            singleVerifyMutation.error?.message ?? batchVerifyMutation.error?.message ?? null
          }
          singleResult={singleVerifyResult}
          batchResult={batchVerifyResult}
          onClose={() => setVerifyTarget(null)}
          onRunSingle={(tokenId, payload, unlockFirst) => {
            setSingleVerifyResult(null);
            singleVerifyMutation.mutate({ tokenId, payload, unlockFirst });
          }}
          onRunBatch={(payload) => {
            setBatchVerifyResult(null);
            batchVerifyMutation.mutate(payload);
          }}
        />
      )}
    </div>
  );
}
