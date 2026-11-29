import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  AppWindow,
  CheckCircle2,
  KeyRound,
  Loader2,
  Plus,
  ShieldCheck,
  UserPlus,
  X,
} from "lucide-react";
import {
  addManualBmApp,
  assignUserToBmApp,
  removeUserFromBmApp,
  saveBmAppSecret,
} from "../api";
import type { BmAppItem, BmSystemUser } from "../types";

interface BmAppsPanelProps {
  bmId: number;
  apps: BmAppItem[];
  systemUsers: BmSystemUser[];
}

export function BmAppsPanel({ bmId, apps, systemUsers }: BmAppsPanelProps) {
  const queryClient = useQueryClient();
  const [manualAppId, setManualAppId] = useState("");
  const [editingSecretAppId, setEditingSecretAppId] = useState<string | null>(null);
  const [secretInput, setSecretInput] = useState("");
  const [verifyWithMeta, setVerifyWithMeta] = useState(true);
  const [selectedSuByApp, setSelectedSuByApp] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-apps", bmId] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users", bmId] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
  };

  const addAppMutation = useMutation({
    mutationFn: () => addManualBmApp(bmId, manualAppId.trim()),
    onSuccess: (appItem) => {
      setManualAppId("");
      setNotice({ tone: "ok", text: `Đã thêm App '${appItem.name}' (${appItem.fb_app_id}).` });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const saveSecretMutation = useMutation({
    mutationFn: (appId: string) =>
      saveBmAppSecret(bmId, appId, {
        app_secret: secretInput.trim(),
        verify_with_meta: verifyWithMeta,
      }),
    onSuccess: (appItem) => {
      setEditingSecretAppId(null);
      setSecretInput("");
      setNotice({
        tone: "ok",
        text: appItem.app_secret_verified
          ? `Đã kiểm chứng & lưu App Secret cho '${appItem.name}' thành công.`
          : `Đã lưu App Secret cho '${appItem.name}'.`,
      });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const assignUserMutation = useMutation({
    mutationFn: (args: { appId: string; suId: string }) =>
      assignUserToBmApp(bmId, args.appId, { fb_system_user_id: args.suId, tasks: ["MANAGE"] }),
    onSuccess: (appItem) => {
      setNotice({ tone: "ok", text: `Đã gán System User vào App '${appItem.name}'.` });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const removeUserMutation = useMutation({
    mutationFn: (args: { appId: string; suId: string }) =>
      removeUserFromBmApp(bmId, args.appId, args.suId),
    onSuccess: (appItem) => {
      setNotice({ tone: "ok", text: `Đã gỡ System User khỏi App '${appItem.name}'.` });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3.5">
        <div className="text-xs text-zinc-400">
          Quản lý các Meta App thuộc BM, gán System User vào App và lưu{" "}
          <strong className="text-zinc-200">App Secret</strong> (mã hóa local) để Gen Token không bị lỗi{" "}
          <code className="text-amber-300">#100 appsecret_proof</code>.
        </div>
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={manualAppId}
            onChange={(e) => setManualAppId(e.target.value)}
            placeholder="Nhập App ID nếu BM chưa liệt kê..."
            className="w-52 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="button"
            disabled={!manualAppId.trim() || addAppMutation.isPending}
            onClick={() => addAppMutation.mutate()}
            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" /> Thêm App
          </button>
        </div>
      </div>

      {notice && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs ${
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

      {apps.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 p-8 text-center text-xs text-zinc-400">
          Chưa phát hiện App nào trong BM. Hãy thêm App ID thủ công ở trên hoặc bấm Quét lại BM.
        </div>
      ) : (
        <div className="space-y-3">
          {apps.map((appItem) => {
            const isEditingSecret = editingSecretAppId === appItem.fb_app_id;
            const unassignedSus = systemUsers.filter(
              (su) => !appItem.assigned_users.some((au) => au.user_id === su.fb_system_user_id),
            );
            const chosenSuId =
              selectedSuByApp[appItem.fb_app_id] ?? unassignedSus[0]?.fb_system_user_id ?? "";

            return (
              <div
                key={appItem.fb_app_id}
                className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4 space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-500/15 text-sky-400">
                      <AppWindow className="h-5 w-5" />
                    </div>
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-white">{appItem.name}</span>
                        {appItem.is_primary_admin_app && (
                          <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
                            ★ App gốc của Admin Token
                          </span>
                        )}
                        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-400">
                          {appItem.ownership_type}
                        </span>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-3 font-mono text-[11px] text-zinc-400">
                        <span>App ID: {appItem.fb_app_id}</span>
                        {appItem.has_app_secret ? (
                          <span className="inline-flex items-center gap-1 font-sans text-emerald-300">
                            <ShieldCheck className="h-3.5 w-3.5" />
                            Secret: {appItem.masked_app_secret}
                            {appItem.app_secret_verified ? " (Đã xác thực)" : ""}
                          </span>
                        ) : (
                          <span className="font-sans text-amber-300">Chưa lưu App Secret</span>
                        )}
                      </div>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      setEditingSecretAppId(isEditingSecret ? null : appItem.fb_app_id);
                      setSecretInput("");
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
                  >
                    <KeyRound className="h-3.5 w-3.5 text-indigo-400" />
                    {appItem.has_app_secret ? "Cập nhật App Secret" : "Nhập App Secret"}
                  </button>
                </div>

                {/* App Secret Form */}
                {isEditingSecret && (
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-indigo-500/30 bg-indigo-500/10 p-3">
                    <input
                      type="password"
                      value={secretInput}
                      onChange={(e) => setSecretInput(e.target.value)}
                      placeholder="Dán App Secret lấy từ Meta Developers -> Cài đặt cơ bản..."
                      className="min-w-[240px] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
                    />
                    <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-200">
                      <input
                        type="checkbox"
                        checked={verifyWithMeta}
                        onChange={(e) => setVerifyWithMeta(e.target.checked)}
                        className="accent-indigo-500"
                      />
                      Kiểm tra khớp với Meta ngay
                    </label>
                    <button
                      type="button"
                      disabled={saveSecretMutation.isPending || !secretInput.trim()}
                      onClick={() => saveSecretMutation.mutate(appItem.fb_app_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                    >
                      {saveSecretMutation.isPending && (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      )}
                      Lưu Secret
                    </button>
                  </div>
                )}

                {/* Assigned System Users on this App */}
                <div className="space-y-2 border-t border-zinc-800/70 pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] font-medium text-zinc-400">
                      Người dùng hệ thống đang gắn vào App ({appItem.assigned_users.length})
                    </span>
                    {unassignedSus.length > 0 && (
                      <div className="flex items-center gap-1.5">
                        <select
                          value={chosenSuId}
                          onChange={(e) =>
                            setSelectedSuByApp((prev) => ({
                              ...prev,
                              [appItem.fb_app_id]: e.target.value,
                            }))
                          }
                          className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-[11px] text-zinc-200"
                        >
                          {unassignedSus.map((su) => (
                            <option key={su.fb_system_user_id} value={su.fb_system_user_id}>
                              {su.name} ({su.role})
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          disabled={!chosenSuId || assignUserMutation.isPending}
                          onClick={() =>
                            assignUserMutation.mutate({
                              appId: appItem.fb_app_id,
                              suId: chosenSuId,
                            })
                          }
                          className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-sky-500 disabled:opacity-50"
                        >
                          <UserPlus className="h-3 w-3" /> Gán
                        </button>
                      </div>
                    )}
                  </div>

                  {appItem.assigned_users.length === 0 ? (
                    <div className="text-[11px] text-zinc-500">
                      Chưa có System User nào được gán trên App này.
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {appItem.assigned_users.map((au) => (
                        <span
                          key={au.user_id}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-[11px] text-zinc-200"
                        >
                          <span>{au.name}</span>
                          <button
                            type="button"
                            onClick={() =>
                              removeUserMutation.mutate({
                                appId: appItem.fb_app_id,
                                suId: au.user_id,
                              })
                            }
                            className="rounded p-0.5 text-zinc-500 hover:bg-rose-500/20 hover:text-rose-300"
                            title="Gỡ khỏi App"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
