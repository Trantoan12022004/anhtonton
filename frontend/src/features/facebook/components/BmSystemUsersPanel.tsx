import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  AppWindow,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  KeyRound,
  Layers,
  Loader2,
  Plus,
  Search,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import {
  assignUserToBmApp,
  bulkRemoveBmPages,
  createBmSystemUser,
  removeUserFromBmApp,
} from "../api";
import type { BmAppItem, BmPagesBatchResult, BmSystemUser } from "../types";
import { GenSystemTokenModal } from "./GenSystemTokenModal";

interface BmSystemUsersPanelProps {
  bmId: number;
  primaryAppId: string | null;
  systemUsers: BmSystemUser[];
  apps: BmAppItem[];
}

export function BmSystemUsersPanel({
  bmId,
  primaryAppId,
  systemUsers,
  apps,
}: BmSystemUsersPanelProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [expandedSuIds, setExpandedSuIds] = useState<string[]>([]);
  const [selectedPagesBySu, setSelectedPagesBySu] = useState<Record<string, string[]>>({});
  const [delaySeconds, setDelaySeconds] = useState<string>("2.5");
  const [assignAppTargetBySu, setAssignAppTargetBySu] = useState<Record<string, string>>({});

  // Create SU form
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState<"EMPLOYEE" | "ADMIN">("EMPLOYEE");

  // Gen Token modal
  const [genTargetSu, setGenTargetSu] = useState<BmSystemUser | null>(null);
  const [batchResult, setBatchResult] = useState<BmPagesBatchResult | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const invalidateBm = () => {
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users", bmId] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages", bmId] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-apps", bmId] });
  };

  const createSuMutation = useMutation({
    mutationFn: () => createBmSystemUser(bmId, { name: newName.trim(), role: newRole }),
    onSuccess: (created) => {
      setNewName("");
      setCreateOpen(false);
      setNotice({
        tone: "ok",
        text: `Đã tạo Người dùng hệ thống '${created.name}' (${created.role}) trên BM.`,
      });
      invalidateBm();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const removePagesMutation = useMutation({
    mutationFn: (args: { suId: string; pageIds: string[] }) =>
      bulkRemoveBmPages(bmId, {
        fb_system_user_id: args.suId,
        fb_page_ids: args.pageIds,
        delay_seconds: Math.max(0, Number(delaySeconds) || 0),
      }),
    onSuccess: (res) => {
      setBatchResult(res);
      setSelectedPagesBySu((prev) => ({ ...prev, [res.fb_system_user_id]: [] }));
      invalidateBm();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const assignAppMutation = useMutation({
    mutationFn: (args: { fbAppId: string; suId: string }) =>
      assignUserToBmApp(bmId, args.fbAppId, {
        fb_system_user_id: args.suId,
        tasks: ["MANAGE"],
      }),
    onSuccess: (appItem) => {
      setNotice({ tone: "ok", text: `Đã gán System User vào App '${appItem.name}'.` });
      invalidateBm();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const removeAppMutation = useMutation({
    mutationFn: (args: { fbAppId: string; suId: string }) =>
      removeUserFromBmApp(bmId, args.fbAppId, args.suId),
    onSuccess: (appItem) => {
      setNotice({ tone: "ok", text: `Đã gỡ System User khỏi App '${appItem.name}'.` });
      invalidateBm();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return systemUsers;
    return systemUsers.filter(
      (s) =>
        s.name.toLowerCase().includes(q) ||
        s.fb_system_user_id.toLowerCase().includes(q) ||
        s.role.toLowerCase().includes(q),
    );
  }, [systemUsers, search]);

  const toggleExpand = (suId: string) => {
    setExpandedSuIds((prev) =>
      prev.includes(suId) ? prev.filter((x) => x !== suId) : [...prev, suId],
    );
  };

  const toggleSelectPage = (suId: string, pid: string) => {
    setSelectedPagesBySu((prev) => {
      const cur = prev[suId] ?? [];
      const next = cur.includes(pid) ? cur.filter((x) => x !== pid) : [...cur, pid];
      return { ...prev, [suId]: next };
    });
  };

  return (
    <div className="space-y-4">
      {/* Top toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative min-w-[240px] flex-1 max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tìm tên System User, ID, role..."
            className="w-full rounded-xl border border-zinc-800 bg-zinc-900 py-2 pl-8 pr-3 text-xs text-zinc-100 outline-none focus:border-indigo-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-[11px] text-zinc-300">
            <Clock className="h-3.5 w-3.5 text-amber-400" />
            <span>Delay gỡ Page (giây):</span>
            <input
              type="number"
              step="0.5"
              min="0"
              max="15"
              value={delaySeconds}
              onChange={(e) => setDelaySeconds(e.target.value)}
              className="w-12 rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-center text-xs text-white"
            />
          </label>
          <button
            type="button"
            onClick={() => setCreateOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <UserPlus className="h-3.5 w-3.5" />
            Tạo System User
          </button>
        </div>
      </div>

      {/* Create System User Inline Form */}
      {createOpen && (
        <div className="flex flex-wrap items-end gap-3 rounded-xl border border-indigo-500/30 bg-indigo-500/10 p-4">
          <div className="min-w-[220px] flex-1">
            <label className="mb-1 block text-xs font-medium text-zinc-200">
              Tên Người dùng hệ thống mới *
            </label>
            <input
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="VD: BotS5"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-zinc-200">Vai trò</label>
            <select
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as "EMPLOYEE" | "ADMIN")}
              className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            >
              <option value="EMPLOYEE">EMPLOYEE (Nhân viên)</option>
              <option value="ADMIN">ADMIN (Quản trị viên)</option>
            </select>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={createSuMutation.isPending || !newName.trim()}
              onClick={() => createSuMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {createSuMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Tạo trên BM
            </button>
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="rounded-lg border border-zinc-700 px-3 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
          </div>
        </div>
      )}

      {notice && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
            notice.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          {notice.tone === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{notice.text}</span>
        </div>
      )}

      {batchResult && (
        <div
          className={`space-y-2 rounded-xl border p-3.5 text-xs ${
            batchResult.stopped_due_to_block
              ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
              : "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
          }`}
        >
          <div className="flex items-center justify-between font-semibold">
            <span>
              Kết quả gỡ Page khỏi {batchResult.system_user_name}: Thành công{" "}
              {batchResult.succeeded_count}/{batchResult.total_requested}
              {batchResult.failed_count > 0 ? ` · Lỗi: ${batchResult.failed_count}` : ""}
              {batchResult.stopped_count > 0 ? ` · Dừng sớm: ${batchResult.stopped_count}` : ""}
            </span>
            <button
              type="button"
              onClick={() => setBatchResult(null)}
              className="text-[11px] opacity-80 hover:opacity-100"
            >
              Đóng
            </button>
          </div>
          {batchResult.stop_reason && <p className="text-rose-200">{batchResult.stop_reason}</p>}
        </div>
      )}

      {/* System Users List */}
      {filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 p-8 text-center text-sm text-zinc-400">
          Chưa có Người dùng hệ thống nào. Hãy bấm <strong>Quét lại BM</strong> ở phía trên.
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((su) => {
            const expanded = expandedSuIds.includes(su.fb_system_user_id);
            const selectedPids = selectedPagesBySu[su.fb_system_user_id] ?? [];
            const availableAppsToAssign = apps.filter(
              (a) => !su.apps.some((sa) => sa.fb_app_id === a.fb_app_id),
            );
            const chosenAppId =
              assignAppTargetBySu[su.fb_system_user_id] ?? availableAppsToAssign[0]?.fb_app_id ?? "";

            return (
              <div
                key={su.fb_system_user_id}
                className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50"
              >
                <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                  <button
                    type="button"
                    onClick={() => toggleExpand(su.fb_system_user_id)}
                    className="flex min-w-0 flex-1 items-center gap-3 text-left"
                  >
                    {expanded ? (
                      <ChevronDown className="h-4 w-4 shrink-0 text-zinc-400" />
                    ) : (
                      <ChevronRight className="h-4 w-4 shrink-0 text-zinc-400" />
                    )}
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Users className="h-4 w-4 text-indigo-400" />
                        <span className="text-sm font-semibold text-white">{su.name}</span>
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                            su.role === "ADMIN"
                              ? "bg-amber-500/20 text-amber-300"
                              : "bg-zinc-800 text-zinc-300"
                          }`}
                        >
                          {su.role}
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                        <span className="font-mono">ID: {su.fb_system_user_id}</span>
                        <span className="inline-flex items-center gap-1 text-emerald-300">
                          <Layers className="h-3 w-3" /> {su.pages_count} Fanpage
                        </span>
                        <span className="inline-flex items-center gap-1 text-sky-300">
                          <AppWindow className="h-3 w-3" /> {su.apps_count} App
                        </span>
                      </div>
                    </div>
                  </button>

                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setGenTargetSu(su)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600/20 px-3 py-1.5 text-xs font-semibold text-indigo-200 ring-1 ring-indigo-500/40 hover:bg-indigo-600/30"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      Gen Token
                    </button>
                  </div>
                </div>

                {expanded && (
                  <div className="grid gap-4 border-t border-zinc-800/80 bg-zinc-950/60 p-4 lg:grid-cols-[1.4fr_1fr]">
                    {/* Owned Fanpages */}
                    <div className="space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="text-xs font-semibold text-zinc-300">
                          Fanpage đang quản lý ({su.pages_count})
                        </div>
                        {selectedPids.length > 0 && (
                          <button
                            type="button"
                            disabled={removePagesMutation.isPending}
                            onClick={() =>
                              removePagesMutation.mutate({
                                suId: su.fb_system_user_id,
                                pageIds: selectedPids,
                              })
                            }
                            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
                          >
                            {removePagesMutation.isPending ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <Trash2 className="h-3 w-3" />
                            )}
                            Gỡ {selectedPids.length} Page khỏi {su.name}
                          </button>
                        )}
                      </div>

                      {selectedPids.length > 10 && (
                        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-200">
                          Đang chọn {selectedPids.length} Page (&gt;10). Hệ thống sẽ chạy tuần tự giãn cách {delaySeconds}s/Page và tự dừng ngay nếu Meta báo #368.
                        </div>
                      )}

                      {su.pages.length === 0 ? (
                        <div className="rounded-xl border border-dashed border-zinc-800 p-4 text-xs text-zinc-500">
                          System User này chưa được gán Fanpage nào.
                        </div>
                      ) : (
                        <div className="max-h-72 divide-y divide-zinc-800/70 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-900/40">
                          {su.pages.map((p) => {
                            const checked = selectedPids.includes(p.fb_page_id);
                            return (
                              <div
                                key={p.fb_page_id}
                                onClick={() => toggleSelectPage(su.fb_system_user_id, p.fb_page_id)}
                                className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2 text-xs hover:bg-zinc-900"
                              >
                                <div className="flex min-w-0 items-center gap-2.5">
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => {}}
                                    className="h-3.5 w-3.5 accent-rose-500"
                                  />
                                  <div className="min-w-0">
                                    <div className="truncate font-medium text-zinc-100">
                                      {p.name}
                                    </div>
                                    <div className="font-mono text-[10px] text-zinc-500">
                                      {p.fb_page_id} · {p.ownership_type}
                                    </div>
                                  </div>
                                </div>
                                <div className="flex shrink-0 items-center gap-2">
                                  <span className="rounded bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300">
                                    {p.followers_count.toLocaleString("vi-VN")} fl
                                  </span>
                                  <button
                                    type="button"
                                    disabled={removePagesMutation.isPending}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      removePagesMutation.mutate({
                                        suId: su.fb_system_user_id,
                                        pageIds: [p.fb_page_id],
                                      });
                                    }}
                                    className="rounded px-2 py-1 text-[11px] text-rose-300 hover:bg-rose-500/15"
                                    title="Gỡ Page này khỏi System User"
                                  >
                                    Gỡ
                                  </button>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>

                    {/* Owned Apps */}
                    <div className="space-y-2.5">
                      <div className="text-xs font-semibold text-zinc-300">
                        App đang được gán ({su.apps_count})
                      </div>

                      {availableAppsToAssign.length > 0 && (
                        <div className="flex items-center gap-2">
                          <select
                            value={chosenAppId}
                            onChange={(e) =>
                              setAssignAppTargetBySu((prev) => ({
                                ...prev,
                                [su.fb_system_user_id]: e.target.value,
                              }))
                            }
                            className="min-w-0 flex-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-100"
                          >
                            {availableAppsToAssign.map((a) => (
                              <option key={a.fb_app_id} value={a.fb_app_id}>
                                {a.name} ({a.fb_app_id})
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            disabled={!chosenAppId || assignAppMutation.isPending}
                            onClick={() =>
                              assignAppMutation.mutate({
                                fbAppId: chosenAppId,
                                suId: su.fb_system_user_id,
                              })
                            }
                            className="shrink-0 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
                          >
                            + Gán App
                          </button>
                        </div>
                      )}

                      {su.apps.length === 0 ? (
                        <div className="rounded-xl border border-dashed border-zinc-800 p-4 text-xs text-zinc-500">
                          Chưa được gán vào App nào.
                        </div>
                      ) : (
                        <div className="space-y-1.5">
                          {su.apps.map((a) => (
                            <div
                              key={a.fb_app_id}
                              className="flex items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-900/50 px-3 py-2 text-xs"
                            >
                              <div className="min-w-0">
                                <div className="truncate font-medium text-zinc-100">{a.name}</div>
                                <div className="font-mono text-[10px] text-zinc-500">
                                  App ID: {a.fb_app_id}
                                </div>
                              </div>
                              <button
                                type="button"
                                disabled={removeAppMutation.isPending}
                                onClick={() =>
                                  removeAppMutation.mutate({
                                    fbAppId: a.fb_app_id,
                                    suId: su.fb_system_user_id,
                                  })
                                }
                                className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
                              >
                                Gỡ App
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {genTargetSu && (
        <GenSystemTokenModal
          bmId={bmId}
          primaryAppId={primaryAppId}
          systemUser={genTargetSu}
          apps={apps}
          onClose={() => setGenTargetSu(null)}
        />
      )}
    </div>
  );
}
