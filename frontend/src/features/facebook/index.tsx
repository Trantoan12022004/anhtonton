import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Building2,
  FolderPlus,
  KeyRound,
  Layers,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  createGroup,
  createToken,
  deleteGroup,
  deleteToken,
  fetchGroups,
  fetchTokens,
  lockToken,
  syncGroupTokens,
  syncToken,
  unlockToken,
  updateGroup,
  updateToken,
  verifyToken,
  verifyTokensBatch,
} from "./api";
import { AddTokenModal } from "./components/AddTokenModal";
import { BmAdminTab } from "./components/BmAdminTab";
import { GroupModal } from "./components/GroupModal";
import { PagesOverviewTab } from "./components/PagesOverviewTab";
import { TokenCard } from "./components/TokenCard";
import { VerifyModal, type VerifyTarget } from "./components/VerifyModal";
import type {
  FbTokenItem,
  TokenBatchVerifyPayload,
  TokenBatchVerifyResponse,
  TokenGroup,
  TokenVerifyPayload,
  TokenVerifyResponse,
} from "./types";

type ActiveTab = "tokens" | "pages" | "bm_admin";
type SidebarFilter =
  | { kind: "all" }
  | { kind: "locked" }
  | { kind: "ungrouped" }
  | { kind: "group"; groupId: number };

export function FacebookPagesModule() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<ActiveTab>("tokens");
  const [filter, setFilter] = useState<SidebarFilter>({ kind: "all" });
  const [search, setSearch] = useState("");
  const [selectedTokenIds, setSelectedTokenIds] = useState<number[]>([]);
  const [banner, setBanner] = useState<{ tone: "ok" | "warn" | "error"; text: string } | null>(
    null,
  );

  // Modals
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [editingGroup, setEditingGroup] = useState<TokenGroup | null>(null);
  const [addTokenOpen, setAddTokenOpen] = useState(false);
  const [verifyTarget, setVerifyTarget] = useState<VerifyTarget | null>(null);
  const [singleVerifyResult, setSingleVerifyResult] = useState<TokenVerifyResponse | null>(null);
  const [batchVerifyResult, setBatchVerifyResult] = useState<TokenBatchVerifyResponse | null>(null);
  const [syncingTokenId, setSyncingTokenId] = useState<number | null>(null);

  const groupsQuery = useQuery({
    queryKey: ["fb-groups"],
    queryFn: fetchGroups,
  });

  const tokensQuery = useQuery({
    queryKey: ["fb-tokens", filter, search],
    queryFn: () =>
      fetchTokens({
        groupId: filter.kind === "group" ? filter.groupId : null,
        ungroupedOnly: filter.kind === "ungrouped",
        lockedFilter: filter.kind === "locked" ? "locked" : null,
        search,
      }),
  });

  const allTokensQuery = useQuery({
    queryKey: ["fb-tokens-count"],
    queryFn: () => fetchTokens(),
  });

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["fb-groups"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-tokens"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-tokens-count"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-page-groups"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-top-reels"] });
  };

  const groupMutation = useMutation({
    mutationFn: (payload: { name: string; description?: string | null; color?: string }) =>
      editingGroup ? updateGroup(editingGroup.id, payload) : createGroup(payload),
    onSuccess: () => {
      setGroupModalOpen(false);
      setEditingGroup(null);
      invalidateAll();
    },
  });

  const deleteGroupMutation = useMutation({
    mutationFn: deleteGroup,
    onSuccess: () => {
      if (filter.kind === "group") setFilter({ kind: "all" });
      invalidateAll();
    },
  });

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

  const updateTokenMutation = useMutation({
    mutationFn: ({ tokenId, groupId }: { tokenId: number; groupId: number | null }) =>
      updateToken(tokenId, groupId === null ? { clear_group: true } : { group_id: groupId }),
    onSuccess: invalidateAll,
  });

  const deleteTokenMutation = useMutation({
    mutationFn: deleteToken,
    onSuccess: (_data, tokenId) => {
      setSelectedTokenIds((prev) => prev.filter((id) => id !== tokenId));
      invalidateAll();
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

  const syncGroupMutation = useMutation({
    mutationFn: syncGroupTokens,
    onSuccess: (res) => {
      setBanner({
        tone: res.failed_count > 0 ? "warn" : "ok",
        text: `Quét nhóm '${res.group_name}': ${res.synced_count} thành công, ${res.failed_count} lỗi/khóa, ${res.skipped_locked_count} bỏ qua vì đang khóa.`,
      });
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

  const groups = groupsQuery.data ?? [];
  const tokens = tokensQuery.data ?? [];
  const allTokens = allTokensQuery.data ?? [];

  const totalTokenCount = allTokens.length;
  const lockedCount = useMemo(() => allTokens.filter((t) => t.is_locked).length, [allTokens]);
  const ungroupedCount = useMemo(
    () => allTokens.filter((t) => t.group_id === null).length,
    [allTokens],
  );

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

  const openVerifyBatch = (title: string, opts: { tokenIds?: number[]; groupId?: number | null }) => {
    setSingleVerifyResult(null);
    setBatchVerifyResult(null);
    singleVerifyMutation.reset();
    batchVerifyMutation.reset();
    setVerifyTarget({ kind: "batch", title, ...opts });
  };

  const activeGroup =
    filter.kind === "group" ? groups.find((g) => g.id === filter.groupId) ?? null : null;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Facebook Pages &amp; System User Token
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Quản lý Nhóm Ca, tự động quét Fanpage, kiểm tra đăng bài thật &amp; đọc thống kê Page, tự khóa Token lỗi.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setEditingGroup(null);
              groupMutation.reset();
              setGroupModalOpen(true);
            }}
            className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <FolderPlus className="h-4 w-4" />
            Tạo nhóm ca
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
          Nhóm Ca &amp; Token ({totalTokenCount})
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
          Tổng quan Fanpage (Độ phủ Token)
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

      {activeTab === "pages" ? (
        <PagesOverviewTab groups={groups} />
      ) : activeTab === "bm_admin" ? (
        <BmAdminTab />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[270px_1fr]">
          {/* Left Groups Sidebar */}
          <div className="space-y-2">
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-2.5">
              <div className="mb-2 px-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                Bộ lọc nhanh
              </div>

              <SidebarButton
                active={filter.kind === "all"}
                label="Tất cả Token"
                count={totalTokenCount}
                onClick={() => setFilter({ kind: "all" })}
              />
              <SidebarButton
                active={filter.kind === "locked"}
                label="Đang bị khóa"
                count={lockedCount}
                tone={lockedCount > 0 ? "red" : "neutral"}
                icon={<Lock className="h-3.5 w-3.5" />}
                onClick={() => setFilter({ kind: "locked" })}
              />
              <SidebarButton
                active={filter.kind === "ungrouped"}
                label="Chưa phân nhóm"
                count={ungroupedCount}
                onClick={() => setFilter({ kind: "ungrouped" })}
              />

              <div className="my-3 border-t border-zinc-800" />

              <div className="mb-2 flex items-center justify-between px-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                  Nhóm Ca ({groups.length})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setEditingGroup(null);
                    groupMutation.reset();
                    setGroupModalOpen(true);
                  }}
                  className="text-xs text-indigo-400 hover:text-indigo-300"
                >
                  + Thêm
                </button>
              </div>

              {groups.length === 0 ? (
                <div className="px-2 py-3 text-xs text-zinc-500">
                  Chưa có nhóm nào. Hãy tạo nhóm VD: Sáng, Chiều, Đêm.
                </div>
              ) : (
                <div className="space-y-1">
                  {groups.map((g) => {
                    const isActive = filter.kind === "group" && filter.groupId === g.id;
                    return (
                      <div
                        key={g.id}
                        className={`group flex items-center justify-between rounded-lg px-2.5 py-2 text-xs transition ${
                          isActive
                            ? "bg-indigo-600/20 text-indigo-200"
                            : "text-zinc-300 hover:bg-zinc-800/70"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => setFilter({ kind: "group", groupId: g.id })}
                          className="flex min-w-0 flex-1 items-center gap-2 text-left"
                        >
                          <span
                            className="h-2.5 w-2.5 shrink-0 rounded-full"
                            style={{ backgroundColor: g.color }}
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1 truncate font-medium">
                              <span className="truncate">{g.name}</span>
                              {g.duplicate_page_ids_in_group.length > 0 && (
                                <span
                                  title={`${g.duplicate_page_ids_in_group.length} Page bị trùng trong nhóm này`}
                                >
                                  <AlertTriangle className="h-3 w-3 text-amber-400" />
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] text-zinc-500">
                              {g.token_count} token · {g.unique_page_count} page
                              {g.locked_token_count > 0 ? ` · ${g.locked_token_count} khóa` : ""}
                            </div>
                          </div>
                        </button>

                        <div className="flex items-center gap-0.5 opacity-0 transition group-hover:opacity-100">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingGroup(g);
                              groupMutation.reset();
                              setGroupModalOpen(true);
                            }}
                            title="Sửa nhóm"
                            className="rounded p-1 text-zinc-400 hover:bg-zinc-700 hover:text-white"
                          >
                            <Pencil className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (
                                window.confirm(
                                  `Xóa nhóm '${g.name}'? Các Token trong nhóm sẽ được giữ lại ở mục Chưa phân nhóm.`,
                                )
                              ) {
                                deleteGroupMutation.mutate(g.id);
                              }
                            }}
                            title="Xóa nhóm"
                            className="rounded p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Right Token Workspace */}
          <div className="space-y-4">
            {/* Group Action Header */}
            {activeGroup && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
                <div className="flex items-center gap-2.5">
                  <span
                    className="h-3.5 w-3.5 rounded-full"
                    style={{ backgroundColor: activeGroup.color }}
                  />
                  <div>
                    <div className="text-sm font-semibold text-white">
                      Nhóm: {activeGroup.name}
                    </div>
                    <div className="text-xs text-zinc-400">
                      {activeGroup.token_count} Token · {activeGroup.unique_page_count} Fanpage duy nhất
                      {activeGroup.description ? ` · ${activeGroup.description}` : ""}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => syncGroupMutation.mutate(activeGroup.id)}
                    disabled={syncGroupMutation.isPending}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${syncGroupMutation.isPending ? "animate-spin" : ""}`}
                    />
                    Quét lại cả nhóm
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      openVerifyBatch(`Nhóm ${activeGroup.name}`, { groupId: activeGroup.id })
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                  >
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Kiểm tra cả nhóm
                  </button>
                </div>
              </div>
            )}

            {/* Search & Batch Verify Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
              <div className="flex items-center gap-3">
                <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
                  <input
                    type="checkbox"
                    checked={allVisibleSelected}
                    onChange={toggleSelectAllVisible}
                    className="h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-indigo-600"
                  />
                  <span>Chọn tất cả ({tokens.length})</span>
                </label>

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
                    openVerifyBatch(
                      activeGroup ? `Nhóm ${activeGroup.name}` : "Toàn bộ Token hiện tại",
                      activeGroup
                        ? { groupId: activeGroup.id }
                        : { tokenIds: visibleTokenIds },
                    )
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
                    groups={groups}
                    selected={selectedTokenIds.includes(tok.id)}
                    onToggleSelect={toggleSelectOne}
                    onChangeGroup={(tokenId, groupId) =>
                      updateTokenMutation.mutate({ tokenId, groupId })
                    }
                    onSync={(tokenId) => syncTokenMutation.mutate(tokenId)}
                    onOpenVerify={openVerifySingle}
                    onLock={(tokenId) => lockMutation.mutate(tokenId)}
                    onUnlockOnly={(tokenId) => unlockOnlyMutation.mutate(tokenId)}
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
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Modals */}
      {groupModalOpen && (
        <GroupModal
          initial={editingGroup}
          isSubmitting={groupMutation.isPending}
          error={groupMutation.error?.message ?? null}
          onClose={() => {
            setGroupModalOpen(false);
            setEditingGroup(null);
          }}
          onSubmit={(payload) => groupMutation.mutate(payload)}
        />
      )}

      {addTokenOpen && (
        <AddTokenModal
          groups={groups}
          defaultGroupId={filter.kind === "group" ? filter.groupId : null}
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

function SidebarButton({
  active,
  label,
  count,
  icon,
  tone = "neutral",
  onClick,
}: {
  active: boolean;
  label: string;
  count: number;
  icon?: React.ReactNode;
  tone?: "neutral" | "red";
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
        active
          ? "bg-indigo-600/20 text-indigo-200"
          : "text-zinc-300 hover:bg-zinc-800/70"
      }`}
    >
      <span className="flex items-center gap-2">
        {icon}
        <span>{label}</span>
      </span>
      <span
        className={`rounded-full px-2 py-0.5 text-[11px] ${
          tone === "red"
            ? "bg-rose-500/20 text-rose-300"
            : "bg-zinc-800 text-zinc-400"
        }`}
      >
        {count}
      </span>
    </button>
  );
}
