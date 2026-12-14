import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  KeyRound,
  Loader2,
  ShieldCheck,
  Sparkles,
  UserPlus,
  X,
  Zap,
} from "lucide-react";
import {
  autoProvisionBmToken,
  fetchBmApps,
  fetchGroups,
  saveBmAppSecret,
} from "../api";
import type {
  BmAutoProvisionTokenResponse,
  BmConnection,
  BmSystemUser,
  PageAssignPace,
} from "../types";

const DEFAULT_SCOPES = [
  "pages_show_list",
  "pages_read_engagement",
  "pages_manage_posts",
  "pages_manage_metadata",
  "pages_read_user_content",
  "read_insights",
];

const EXTRA_SCOPES = ["business_management", "pages_manage_engagement"];

const FULL_TASKS = ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"];
const CONTENT_ONLY_TASKS = ["CREATE_CONTENT", "MODERATE", "ANALYZE"];

interface AutoProvisionTokenModalProps {
  bmConnection: BmConnection;
  systemUsers: BmSystemUser[];
  onClose: () => void;
  onSuccess: (res: BmAutoProvisionTokenResponse) => void;
}

export function AutoProvisionTokenModal({
  bmConnection,
  systemUsers,
  onClose,
  onSuccess,
}: AutoProvisionTokenModalProps) {
  const queryClient = useQueryClient();

  const appsQuery = useQuery({
    queryKey: ["fb-bm-apps", bmConnection.id],
    queryFn: () => fetchBmApps(bmConnection.id),
  });

  const groupsQuery = useQuery({
    queryKey: ["fb-groups"],
    queryFn: fetchGroups,
  });

  const apps = appsQuery.data ?? [];
  const groups = groupsQuery.data ?? [];

  const [selectedAppId, setSelectedAppId] = useState<string>("");
  const [manualAppMode, setManualAppMode] = useState(false);
  const [manualAppId, setManualAppId] = useState("");
  const [manualAppName, setManualAppName] = useState("");
  const [appSecretInput, setAppSecretInput] = useState("");
  const [replaceSavedSecret, setReplaceSavedSecret] = useState(false);
  const [saveSecretLocally, setSaveSecretLocally] = useState(true);

  const [suMode, setSuMode] = useState<"create" | "existing">("create");
  const [newSuName, setNewSuName] = useState("");
  // Way 2 default: EMPLOYEE (no 7-day Meta restriction, full Page tasks & permanent token!)
  const [newSuRole, setNewSuRole] = useState<"EMPLOYEE" | "ADMIN">("EMPLOYEE");
  const [existingSuId, setExistingSuId] = useState<string>(
    systemUsers[0]?.fb_system_user_id ?? "",
  );

  const [tokenName, setTokenName] = useState("");
  const [groupId, setGroupId] = useState<string>("");
  const [scopes, setScopes] = useState<string[]>(DEFAULT_SCOPES);

  const [autoAssignEnabled, setAutoAssignEnabled] = useState(
    bmConnection.unassigned_pages_count > 0,
  );
  const [assignPageCount, setAssignPageCount] = useState<number>(
    bmConnection.unassigned_pages_count > 0
      ? Math.min(100, bmConnection.unassigned_pages_count)
      : 100,
  );
  const [assignAllUnassigned, setAssignAllUnassigned] = useState(false);
  const [taskPreset, setTaskPreset] = useState<"full" | "content_only">("full");
  const [pacePreset, setPacePreset] = useState<PageAssignPace>("batch_fast");
  const [secretBanner, setSecretBanner] = useState<string | null>(null);

  useEffect(() => {
    if (apps.length > 0 && !selectedAppId && !manualAppMode) {
      const preferred = apps.find((a) => a.has_app_secret) ?? apps[0];
      setSelectedAppId(preferred.fb_app_id);
    } else if (apps.length === 0 && !appsQuery.isLoading) {
      setManualAppMode(true);
    }
  }, [apps, appsQuery.isLoading, selectedAppId, manualAppMode]);

  useEffect(() => {
    if (systemUsers.length > 0 && !existingSuId) {
      setExistingSuId(systemUsers[0].fb_system_user_id);
    }
  }, [systemUsers, existingSuId]);

  const effectiveAppId = manualAppMode ? manualAppId.trim() : selectedAppId.trim();
  const activeApp = useMemo(
    () => apps.find((a) => a.fb_app_id === effectiveAppId) ?? null,
    [apps, effectiveAppId],
  );
  const hasSavedSecret = Boolean(activeApp?.has_app_secret);

  const openBusinessSettings = () => {
    const url = `https://business.facebook.com/settings/system-users?business_id=${encodeURIComponent(bmConnection.business_id)}`;
    if (window.desktopApi?.openInAppBrowser) {
      void window.desktopApi.openInAppBrowser(url, {
        title: `Meta Business Settings — System Users (${bmConnection.name})`,
        width: 1200,
        height: 820,
      });
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const saveSecretMutation = useMutation({
    mutationFn: () =>
      saveBmAppSecret(bmConnection.id, effectiveAppId, {
        app_secret: appSecretInput.trim(),
        app_name: manualAppMode ? manualAppName.trim() || undefined : undefined,
      }),
    onSuccess: (saved) => {
      setSecretBanner(
        `Đã lưu App Secret (${saved.masked_app_secret ?? "đã ẩn"}) cho App ${saved.name}.`,
      );
      setAppSecretInput("");
      setReplaceSavedSecret(false);
      setManualAppMode(false);
      setSelectedAppId(saved.fb_app_id);
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-apps", bmConnection.id] });
    },
  });

  const provisionMutation = useMutation({
    mutationFn: () =>
      autoProvisionBmToken(bmConnection.id, {
        fb_app_id: effectiveAppId,
        app_secret:
          !hasSavedSecret || replaceSavedSecret ? appSecretInput.trim() || null : null,
        save_app_secret: saveSecretLocally,
        app_name: manualAppMode ? manualAppName.trim() || null : null,
        system_user_mode: suMode,
        new_system_user_name: suMode === "create" ? newSuName.trim() : null,
        new_system_user_role: newSuRole,
        existing_system_user_id: suMode === "existing" ? existingSuId : null,
        token_name: tokenName.trim() || null,
        group_id: groupId ? Number(groupId) : null,
        scopes,
        assign_pages_mode: autoAssignEnabled ? "unassigned_n" : "none",
        assign_page_count: assignAllUnassigned
          ? 0
          : Math.max(1, Math.min(500, Number(assignPageCount) || 1)),
        tasks: taskPreset === "full" ? FULL_TASKS : CONTENT_ONLY_TASKS,
        pace_preset: pacePreset,
        auto_sync_tokens: true,
      }),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-apps", bmConnection.id] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users", bmConnection.id] });
      void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages", bmConnection.id] });
      onSuccess(res);
    },
  });

  const toggleScope = (scope: string) => {
    setScopes((prev) =>
      prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope],
    );
  };

  const needsSecretNow = !hasSavedSecret || replaceSavedSecret;
  const canSubmit =
    !provisionMutation.isPending &&
    effectiveAppId.length >= 4 &&
    (!needsSecretNow || appSecretInput.trim().length >= 8) &&
    scopes.length > 0 &&
    (suMode === "create" ? newSuName.trim().length >= 2 : existingSuId.trim().length > 0);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    provisionMutation.mutate();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-500/15 text-indigo-300">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">
                Tạo System User (EMPLOYEE) &amp; Lấy Token Vĩnh Viễn
              </h2>
              <p className="text-xs text-zinc-400">
                BM: <strong className="text-zinc-200">{bmConnection.name}</strong> ({bmConnection.business_id}) · Mặc định tạo vai trò <strong className="text-emerald-300">EMPLOYEE</strong> để không dính luật 7 ngày của Meta.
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

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {/* 1. Meta App & App Secret */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-zinc-200">
                1. Chọn Meta App &amp; App Secret (sinh Token không hết hạn)
              </span>
              {apps.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setManualAppMode((prev) => !prev);
                    setSecretBanner(null);
                  }}
                  className="text-[11px] text-indigo-300 hover:underline"
                >
                  {manualAppMode ? "Chọn từ danh sách App BM" : "+ Nhập App ID thủ công"}
                </button>
              )}
            </div>

            {appsQuery.isLoading ? (
              <div className="flex items-center gap-2 text-xs text-zinc-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Đang tải danh sách Meta App của BM...
              </div>
            ) : !manualAppMode && apps.length > 0 ? (
              <select
                value={selectedAppId}
                onChange={(e) => {
                  setSelectedAppId(e.target.value);
                  setReplaceSavedSecret(false);
                  setSecretBanner(null);
                }}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              >
                {apps.map((a) => (
                  <option key={a.fb_app_id} value={a.fb_app_id}>
                    {a.name} (App ID: {a.fb_app_id}){" "}
                    {a.has_app_secret ? "✓ Đã lưu Secret" : "— Chưa có Secret"}
                  </option>
                ))}
              </select>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">Meta App ID *</label>
                  <input
                    type="text"
                    value={manualAppId}
                    onChange={(e) => setManualAppId(e.target.value)}
                    placeholder="VD: 123456789012345"
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">
                    Tên gợi nhớ App (tùy chọn)
                  </label>
                  <input
                    type="text"
                    value={manualAppName}
                    onChange={(e) => setManualAppName(e.target.value)}
                    placeholder="VD: AutoReels Production App"
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                  />
                </div>
              </div>
            )}

            {hasSavedSecret && !replaceSavedSecret ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  <span>
                    Đã lưu sẵn App Secret:{" "}
                    <code className="text-emerald-100">{activeApp?.masked_app_secret}</code>
                    {activeApp?.app_secret_verified ? " (Đã xác thực)" : ""}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setReplaceSavedSecret(true)}
                  className="text-[11px] text-emerald-100 underline hover:text-white"
                >
                  Đổi Secret khác
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="password"
                    value={appSecretInput}
                    onChange={(e) => setAppSecretInput(e.target.value)}
                    placeholder="Dán Meta App Secret (developers.facebook.com → Settings → Basic)..."
                    className="min-w-[220px] flex-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                  />
                  {effectiveAppId.length >= 4 && appSecretInput.trim().length >= 8 && (
                    <button
                      type="button"
                      disabled={saveSecretMutation.isPending}
                      onClick={() => saveSecretMutation.mutate()}
                      className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-[11px] font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                    >
                      {saveSecretMutation.isPending ? "Đang lưu..." : "Lưu Secret ngay"}
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                  <label className="flex cursor-pointer items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={saveSecretLocally}
                      onChange={(e) => setSaveSecretLocally(e.target.checked)}
                      className="accent-indigo-500"
                    />
                    <span>Lưu App Secret cục bộ (chỉ nhập 1 lần cho các lần sau)</span>
                  </label>
                  {hasSavedSecret && (
                    <button
                      type="button"
                      onClick={() => {
                        setReplaceSavedSecret(false);
                        setAppSecretInput("");
                      }}
                      className="text-zinc-400 hover:text-zinc-200"
                    >
                      Dùng lại Secret đã lưu
                    </button>
                  )}
                </div>
              </div>
            )}

            {secretBanner && (
              <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-200">
                {secretBanner}
              </div>
            )}
            {saveSecretMutation.error && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-200">
                {(saveSecretMutation.error as Error).message}
              </div>
            )}
          </div>

          {/* 2. System User & Target Token */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-zinc-200">
                2. Người dùng hệ thống (System User) &amp; Cấu hình Token
              </span>
              <button
                type="button"
                onClick={openBusinessSettings}
                className="inline-flex items-center gap-1 text-[11px] text-sky-300 hover:underline"
              >
                <ExternalLink className="h-3 w-3" />
                Mở Business Settings (trong app)
              </button>
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <label
                className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                  suMode === "create"
                    ? "border-indigo-500/60 bg-indigo-500/10 text-white"
                    : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                }`}
              >
                <input
                  type="radio"
                  name="su-mode"
                  checked={suMode === "create"}
                  onChange={() => setSuMode("create")}
                  className="mt-0.5 accent-indigo-500"
                />
                <div>
                  <div className="font-medium">Tạo System User mới trong BM</div>
                  <div className="text-[10px] text-zinc-400">
                    Mặc định vai trò <strong>EMPLOYEE</strong> — đủ quyền đăng Reels &amp; không bị khóa 7 ngày.
                  </div>
                </div>
              </label>

              <label
                className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-xs ${
                  suMode === "existing"
                    ? "border-indigo-500/60 bg-indigo-500/10 text-white"
                    : "border-zinc-800 bg-zinc-900/50 text-zinc-300"
                }`}
              >
                <input
                  type="radio"
                  name="su-mode"
                  checked={suMode === "existing"}
                  onChange={() => setSuMode("existing")}
                  className="mt-0.5 accent-indigo-500"
                />
                <div>
                  <div className="font-medium">Dùng System User có sẵn</div>
                  <div className="text-[10px] text-zinc-400">
                    Sinh Token vĩnh viễn mới cho 1 System User đã có trong BM này.
                  </div>
                </div>
              </label>
            </div>

            {suMode === "create" ? (
              <div className="space-y-2">
                <div className="grid gap-2 sm:grid-cols-3">
                  <div className="sm:col-span-2">
                    <label className="mb-1 block text-[11px] text-zinc-400">
                      Tên Người dùng hệ thống mới *
                    </label>
                    <input
                      type="text"
                      value={newSuName}
                      onChange={(e) => setNewSuName(e.target.value)}
                      placeholder="VD: AutoReels Worker 01"
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-zinc-400">Vai trò BM</label>
                    <select
                      value={newSuRole}
                      onChange={(e) => setNewSuRole(e.target.value as "EMPLOYEE" | "ADMIN")}
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                    >
                      <option value="EMPLOYEE">EMPLOYEE (Nhân viên — Khuyên dùng)</option>
                      <option value="ADMIN">ADMIN (Cần BM/Admin &gt; 7 ngày)</option>
                    </select>
                  </div>
                </div>

                {newSuRole === "ADMIN" && (
                  <div className="flex items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2 text-[11px] text-amber-200">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" />
                    <span>
                      Meta yêu cầu Admin hoạt động tối thiểu <strong>7 ngày</strong> mới tạo được Admin System User khác. Để đăng Reels &amp; giữ 50–100 Page, chỉ cần chọn <strong>EMPLOYEE (Nhân viên)</strong>.
                    </span>
                  </div>
                )}
              </div>
            ) : (
              <div>
                <label className="mb-1 block text-[11px] text-zinc-400">
                  Chọn Người dùng hệ thống có sẵn *
                </label>
                {systemUsers.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-zinc-700 p-2.5 text-xs text-zinc-400">
                    Chưa có System User nào trong danh sách. Hãy chọn &ldquo;Tạo System User mới&rdquo;.
                  </div>
                ) : (
                  <select
                    value={existingSuId}
                    onChange={(e) => setExistingSuId(e.target.value)}
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                  >
                    {systemUsers.map((su) => (
                      <option key={su.fb_system_user_id} value={su.fb_system_user_id}>
                        {su.name} ({su.role}) · Đang có {su.pages_count} Page · ID:{" "}
                        {su.fb_system_user_id}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}

            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[11px] text-zinc-400">
                  Tên Token hiển thị trong App (để trống sẽ lấy theo tên SU)
                </label>
                <input
                  type="text"
                  value={tokenName}
                  onChange={(e) => setTokenName(e.target.value)}
                  placeholder="VD: Token Reels Lô 1"
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-zinc-400">
                  Lưu vào Nhóm Token (tùy chọn)
                </label>
                <select
                  value={groupId}
                  onChange={(e) => setGroupId(e.target.value)}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">— Chưa phân nhóm —</option>
                  {groups.map((g) => (
                    <option key={g.id} value={String(g.id)}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {/* Scopes */}
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                <span>Quyền (Scopes) cấp cho Token ({scopes.length} đã chọn):</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setScopes(DEFAULT_SCOPES)}
                    className="text-indigo-300 hover:underline"
                  >
                    Chuẩn Đăng Reels &amp; Thống kê
                  </button>
                  <button
                    type="button"
                    onClick={() => setScopes([...DEFAULT_SCOPES, "business_management"])}
                    className="text-emerald-300 hover:underline"
                  >
                    + business_management
                  </button>
                </div>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {[...DEFAULT_SCOPES, ...EXTRA_SCOPES].map((sc) => {
                  const active = scopes.includes(sc);
                  return (
                    <button
                      key={sc}
                      type="button"
                      onClick={() => toggleScope(sc)}
                      className={`rounded-md border px-2 py-1 font-mono text-[11px] transition ${
                        active
                          ? "border-indigo-500/60 bg-indigo-500/20 text-indigo-100"
                          : "border-zinc-800 bg-zinc-900 text-zinc-500 hover:text-zinc-300"
                      }`}
                    >
                      {active ? "✓ " : "+ "}
                      {sc}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* 3. Optional Auto-Assign Unassigned Pages */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <label className="flex cursor-pointer items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-zinc-200">
                <input
                  type="checkbox"
                  checked={autoAssignEnabled}
                  onChange={(e) => setAutoAssignEnabled(e.target.checked)}
                  className="accent-emerald-500"
                />
                <UserPlus className="h-3.5 w-3.5 text-emerald-400" />
                <span>3. Tự động gán Page chưa chỉ định vào Token mới ngay sau khi sinh</span>
              </div>
              <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-300">
                {bmConnection.unassigned_pages_count} Page chưa chỉ định
              </span>
            </label>

            {autoAssignEnabled && (
              <div className="space-y-3 border-t border-zinc-800/80 pt-3">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="text-zinc-300">Số Page muốn gán (linh hoạt):</span>
                  <input
                    type="number"
                    min={1}
                    max={500}
                    disabled={assignAllUnassigned}
                    value={assignPageCount}
                    onChange={(e) => {
                      setAssignAllUnassigned(false);
                      setAssignPageCount(Number(e.target.value));
                    }}
                    className="w-20 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-center text-xs font-semibold text-white disabled:opacity-45 focus:border-emerald-500 focus:outline-none"
                  />
                  <div className="flex flex-wrap items-center gap-1">
                    {[20, 50, 100, 200].map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => {
                          setAssignAllUnassigned(false);
                          setAssignPageCount(preset);
                        }}
                        className={`rounded px-2 py-0.5 text-[11px] ${
                          !assignAllUnassigned && assignPageCount === preset
                            ? "bg-emerald-600 text-white"
                            : "bg-zinc-800 text-zinc-300 hover:bg-zinc-700"
                        }`}
                      >
                        {preset}
                      </button>
                    ))}
                    <button
                      type="button"
                      onClick={() => setAssignAllUnassigned(true)}
                      className={`rounded px-2 py-0.5 text-[11px] ${
                        assignAllUnassigned
                          ? "bg-emerald-600 text-white"
                          : "bg-zinc-800 text-zinc-300 hover:bg-zinc-700"
                      }`}
                    >
                      Tất cả ({Math.min(500, bmConnection.unassigned_pages_count)})
                    </button>
                  </div>
                </div>

                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="flex items-center gap-2 text-[11px]">
                    <span className="text-zinc-400">Quyền gán:</span>
                    <select
                      value={taskPreset}
                      onChange={(e) => setTaskPreset(e.target.value as "full" | "content_only")}
                      className="flex-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
                    >
                      <option value="full">Full quyền (MANAGE + Đăng bài + Thống kê)</option>
                      <option value="content_only">Chỉ đăng bài &amp; Thống kê</option>
                    </select>
                  </div>
                  <div className="flex items-center gap-2 text-[11px]">
                    <span className="text-zinc-400">Nhịp độ:</span>
                    <select
                      value={pacePreset}
                      onChange={(e) => setPacePreset(e.target.value as PageAssignPace)}
                      className="flex-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-none"
                    >
                      <option value="batch_fast">Batch Nhanh (20 Page/lô — Khuyên dùng)</option>
                      <option value="safe">An toàn chuẩn (tuần tự 4–8s)</option>
                      <option value="ultra_safe">Siêu an toàn (tuần tự 8–15s)</option>
                    </select>
                  </div>
                </div>

                <div className="flex items-center gap-1.5 text-[11px] text-emerald-300/90">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    Hệ thống tự áp dụng Circuit Breaker (50% Usage) và quét lại <code>/me/accounts</code> ngay sau khi gán xong để lấy Page Access Token vĩnh viễn.
                  </span>
                </div>
              </div>
            )}
          </div>

          {bmConnection.is_locked && (
            <div className="flex items-center gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-300" />
              <span>
                Token Quản trị viên BM này đang bị khóa/hết hạn. Hãy đóng modal và bấm{" "}
                <strong>Cập nhật Token BM</strong> trước.
              </span>
            </div>
          )}

          {provisionMutation.error && (
            <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
              {(provisionMutation.error as Error).message}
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
              disabled={!canSubmit || bmConnection.is_locked}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-45"
            >
              {provisionMutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Đang tạo System User &amp; sinh Token...
                </>
              ) : (
                <>
                  {autoAssignEnabled ? (
                    <Zap className="h-3.5 w-3.5" />
                  ) : (
                    <KeyRound className="h-3.5 w-3.5" />
                  )}
                  {autoAssignEnabled
                    ? `Sinh Token & Tự gán ${assignAllUnassigned ? "tất cả" : assignPageCount} Page`
                    : "Sinh & Lưu System User Token"}
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
