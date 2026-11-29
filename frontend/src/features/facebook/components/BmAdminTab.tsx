import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AppWindow,
  Building2,
  Layers,
  Loader2,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Users,
} from "lucide-react";
import {
  createBmConnection,
  deleteBmConnection,
  fetchBmApps,
  fetchBmConnections,
  fetchBmSystemUsers,
  syncBmConnection,
} from "../api";
import { AddBmConnectionModal } from "./AddBmConnectionModal";
import { BmAppsPanel } from "./BmAppsPanel";
import { BmSystemUsersPanel } from "./BmSystemUsersPanel";
import { BmUnassignedPagesPanel } from "./BmUnassignedPagesPanel";

type BmSubTab = "system_users" | "pages" | "apps";

export function BmAdminTab() {
  const queryClient = useQueryClient();
  const [selectedBmId, setSelectedBmId] = useState<number | null>(null);
  const [subTab, setSubTab] = useState<BmSubTab>("system_users");
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const connectionsQuery = useQuery({
    queryKey: ["fb-bm-connections"],
    queryFn: fetchBmConnections,
  });

  const connections = connectionsQuery.data ?? [];

  useEffect(() => {
    if (connections.length === 0) {
      setSelectedBmId(null);
      return;
    }
    if (selectedBmId === null || !connections.some((c) => c.id === selectedBmId)) {
      setSelectedBmId(connections[0].id);
    }
  }, [connections, selectedBmId]);

  const activeConn = connections.find((c) => c.id === selectedBmId) ?? null;

  const systemUsersQuery = useQuery({
    queryKey: ["fb-bm-system-users", activeConn?.id],
    queryFn: () => fetchBmSystemUsers(activeConn!.id),
    enabled: Boolean(activeConn),
  });

  const appsQuery = useQuery({
    queryKey: ["fb-bm-apps", activeConn?.id],
    queryFn: () => fetchBmApps(activeConn!.id),
    enabled: Boolean(activeConn),
  });

  const invalidateBm = (bmId?: number) => {
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
    if (bmId) {
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users", bmId] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-apps", bmId] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages", bmId] });
    }
  };

  const addMutation = useMutation({
    mutationFn: createBmConnection,
    onSuccess: (res) => {
      setAddModalOpen(false);
      setSelectedBmId(res.connection.id);
      setBanner({ tone: "ok", text: res.message });
      invalidateBm(res.connection.id);
    },
  });

  const syncMutation = useMutation({
    mutationFn: (bmId: number) => syncBmConnection(bmId),
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      invalidateBm(res.connection.id);
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteMutation = useMutation({
    mutationFn: (bmId: number) => deleteBmConnection(bmId),
    onSuccess: (_d, bmId) => {
      setBanner({ tone: "ok", text: "Đã gỡ kết nối BM khỏi tab Quản trị BM." });
      invalidateBm(bmId);
    },
  });

  return (
    <div className="space-y-5">
      {/* Top BM Connection Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
            <Building2 className="h-5 w-5" />
          </div>
          {connections.length > 0 ? (
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={activeConn?.id ?? ""}
                  onChange={(e) => setSelectedBmId(Number(e.target.value))}
                  className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-sm font-semibold text-white focus:border-emerald-500 focus:outline-none"
                >
                  {connections.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} (BM ID: {c.business_id})
                    </option>
                  ))}
                </select>
                {activeConn && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                    <ShieldCheck className="h-3 w-3" />
                    {activeConn.admin_fb_user_name} ({activeConn.admin_role})
                  </span>
                )}
              </div>
              {activeConn && (
                <div className="text-[11px] text-zinc-400">
                  Admin Token: <code className="text-zinc-300">{activeConn.masked_token}</code>
                  {activeConn.primary_app_name && (
                    <span>
                      {" "}
                      · App gốc: <strong className="text-zinc-200">{activeConn.primary_app_name}</strong> (
                      {activeConn.primary_app_id})
                    </span>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div>
              <div className="text-sm font-semibold text-white">
                Quản trị Business Manager (Độc lập)
              </div>
              <div className="text-xs text-zinc-400">
                Kết nối Admin System User Token để quét System Users, Apps, Fanpage chưa chỉ định &amp; Gen Token.
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {activeConn && (
            <>
              <button
                type="button"
                disabled={syncMutation.isPending}
                onClick={() => syncMutation.mutate(activeConn.id)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${syncMutation.isPending ? "animate-spin" : ""}`}
                />
                Quét lại BM
              </button>
              <button
                type="button"
                disabled={deleteMutation.isPending}
                onClick={() => {
                  if (
                    window.confirm(
                      `Gỡ kết nối BM '${activeConn.name}' khỏi app? (Không ảnh hưởng gì trên Meta BM thật)`,
                    )
                  ) {
                    deleteMutation.mutate(activeConn.id);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => {
              addMutation.reset();
              setAddModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
          >
            <Plus className="h-3.5 w-3.5" />
            Thêm BM Admin Token
          </button>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-75 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {connectionsQuery.isLoading ? (
        <div className="flex items-center justify-center py-12 text-xs text-zinc-400">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải kết nối BM...
        </div>
      ) : !activeConn ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-10 text-center">
          <Building2 className="mx-auto h-10 w-10 text-emerald-400/70" />
          <h3 className="mt-3 text-base font-semibold text-white">Chưa kết nối BM Admin nào</h3>
          <p className="mx-auto mt-1 max-w-md text-xs text-zinc-400">
            Bấm <strong>Thêm BM Admin Token</strong> để quét danh sách Người dùng hệ thống, tài sản đang giữ, App BM, các Fanpage chưa chỉ định (kèm số FL) và Gen Token.
          </p>
        </div>
      ) : (
        <>
          {/* Summary Cards */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <StatCard label="Người dùng hệ thống" value={activeConn.total_system_users} />
            <StatCard label="App trong BM" value={activeConn.total_apps} />
            <StatCard label="Tổng Page BM" value={activeConn.total_pages} />
            <StatCard
              label="Page chưa chỉ định"
              value={activeConn.unassigned_pages_count}
              tone="amber"
            />
            <StatCard
              label="Page đã loại (cục bộ)"
              value={activeConn.excluded_pages_count}
              tone="rose"
            />
          </div>

          {/* Sub-navigation */}
          <div className="flex flex-wrap gap-2 border-b border-zinc-800 pb-3">
            {[
              {
                id: "system_users" as const,
                label: `Người dùng hệ thống (${activeConn.total_system_users})`,
                icon: <Users className="h-3.5 w-3.5" />,
              },
              {
                id: "pages" as const,
                label: `Page chưa chỉ định (${activeConn.unassigned_pages_count})`,
                icon: <Layers className="h-3.5 w-3.5" />,
              },
              {
                id: "apps" as const,
                label: `App của BM (${activeConn.total_apps})`,
                icon: <AppWindow className="h-3.5 w-3.5" />,
              },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setSubTab(t.id)}
                className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-medium transition ${
                  subTab === t.id
                    ? "bg-emerald-600 text-white"
                    : "bg-zinc-900 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                }`}
              >
                {t.icon}
                {t.label}
              </button>
            ))}
          </div>

          {subTab === "system_users" ? (
            <BmSystemUsersPanel
              bmId={activeConn.id}
              primaryAppId={activeConn.primary_app_id}
              systemUsers={systemUsersQuery.data ?? []}
              apps={appsQuery.data ?? []}
            />
          ) : subTab === "pages" ? (
            <BmUnassignedPagesPanel
              bmId={activeConn.id}
              systemUsers={systemUsersQuery.data ?? []}
              unassignedCount={activeConn.unassigned_pages_count}
              excludedCount={activeConn.excluded_pages_count}
            />
          ) : (
            <BmAppsPanel
              bmId={activeConn.id}
              apps={appsQuery.data ?? []}
              systemUsers={systemUsersQuery.data ?? []}
            />
          )}
        </>
      )}

      {addModalOpen && (
        <AddBmConnectionModal
          isSubmitting={addMutation.isPending}
          error={addMutation.error ? (addMutation.error as Error).message : null}
          onClose={() => setAddModalOpen(false)}
          onSubmit={(payload) => addMutation.mutate(payload)}
        />
      )}
    </div>
  );
}

function StatCard({
  label,
  value,
  tone = "neutral",
}: {
  label: string;
  value: number;
  tone?: "neutral" | "amber" | "rose";
}) {
  const cls =
    tone === "amber"
      ? "text-amber-300"
      : tone === "rose"
        ? "text-rose-300"
        : "text-white";
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 px-3.5 py-3">
      <div className="text-[11px] text-zinc-400">{label}</div>
      <div className={`mt-1 text-xl font-bold ${cls}`}>{value}</div>
    </div>
  );
}
