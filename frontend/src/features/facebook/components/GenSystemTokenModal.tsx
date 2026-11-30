import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Check, CheckCircle2, Copy, KeyRound, Loader2, ShieldAlert, X } from "lucide-react";
import { generateBmSystemUserToken } from "../api";
import type { BmAppItem, BmGenTokenResponse, BmSystemUser } from "../types";

const DEFAULT_SCOPES = [
  "pages_show_list",
  "pages_read_engagement",
  "pages_manage_posts",
  "pages_manage_metadata",
  "read_insights",
  "business_management",
];

interface GenSystemTokenModalProps {
  bmId: number;
  primaryAppId: string | null;
  systemUser: BmSystemUser;
  apps: BmAppItem[];
  onClose: () => void;
}

export function GenSystemTokenModal({
  bmId,
  primaryAppId,
  systemUser,
  apps,
  onClose,
}: GenSystemTokenModalProps) {
  const preferredApp =
    apps.find((a) => a.fb_app_id === primaryAppId) ?? apps.find((a) => a.has_app_secret) ?? apps[0];

  const [selectedAppId, setSelectedAppId] = useState(preferredApp?.fb_app_id ?? "");
  const [selectedScopes, setSelectedScopes] = useState<string[]>(DEFAULT_SCOPES);
  const [secretOverride, setSecretOverride] = useState("");
  const [result, setResult] = useState<BmGenTokenResponse | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!selectedAppId && preferredApp) {
      setSelectedAppId(preferredApp.fb_app_id);
    }
  }, [selectedAppId, preferredApp]);

  const currentApp = apps.find((a) => a.fb_app_id === selectedAppId) ?? null;

  const genMutation = useMutation({
    mutationFn: () =>
      generateBmSystemUserToken(bmId, systemUser.fb_system_user_id, {
        fb_app_id: selectedAppId,
        scopes: selectedScopes,
        app_secret_override: secretOverride.trim() || null,
      }),
    onSuccess: (res) => {
      setResult(res);
      setCopied(false);
    },
  });

  const toggleScope = (sc: string) => {
    setSelectedScopes((prev) =>
      prev.includes(sc) ? prev.filter((x) => x !== sc) : [...prev, sc],
    );
  };

  const handleCopy = async () => {
    if (!result?.access_token) return;
    await navigator.clipboard.writeText(result.access_token);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="h-5 w-5 text-indigo-400" />
            <div>
              <h2 className="text-base font-semibold text-white">
                Gen Token cho System User: {systemUser.name}
              </h2>
              <p className="font-mono text-[11px] text-zinc-400">
                ID: {systemUser.fb_system_user_id} · Role: {systemUser.role}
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

        {result ? (
          <div className="mt-5 space-y-4">
            <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
              <span>
                Đã tạo Access Token mới cho <strong>{result.system_user_name}</strong> qua App{" "}
                <strong>{result.app_name}</strong>. Hãy sao chép ngay để sử dụng!
              </span>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-zinc-300">Access Token vừa tạo</label>
              <textarea
                readOnly
                rows={4}
                value={result.access_token}
                onClick={(e) => (e.target as HTMLTextAreaElement).select()}
                className="w-full rounded-xl border border-indigo-500/40 bg-zinc-950 p-3 font-mono text-xs text-emerald-300 outline-none"
              />
            </div>

            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setResult(null)}
                className="rounded-lg border border-zinc-700 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Gen lại token khác
              </button>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleCopy()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
                >
                  {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                  {copied ? "Đã sao chép Token!" : "Sao chép Token"}
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
                >
                  Đóng
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="mt-4 space-y-4">
            {/* App selector */}
            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-zinc-300">
                Chọn Meta App cấp Token *
              </label>
              <select
                value={selectedAppId}
                onChange={(e) => setSelectedAppId(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
              >
                <option value="">-- Chọn App --</option>
                {apps.map((a) => (
                  <option key={a.fb_app_id} value={a.fb_app_id}>
                    {a.name} ({a.fb_app_id})
                    {a.is_primary_admin_app ? " ★ App gốc Admin" : ""}
                    {a.has_app_secret ? " [Đã có Secret]" : " [Chưa có Secret]"}
                  </option>
                ))}
              </select>

              {currentApp && primaryAppId && currentApp.fb_app_id !== primaryAppId && (
                <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-[11px] text-amber-200">
                  <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                  <span>
                    BM Admin Token hiện thuộc App <code>{primaryAppId}</code>. Nếu chọn App khác sẽ bị Meta báo lỗi{" "}
                    <code>#100 appsecret_proof</code> — hãy chọn đúng App gốc Admin hoặc kết nối Admin Token của App này.
                  </span>
                </div>
              )}
            </div>

            {/* Optional secret override */}
            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-zinc-300">
                App Secret{" "}
                {currentApp?.has_app_secret
                  ? `(Đã lưu: ${currentApp.masked_app_secret} — để trống để dùng luôn)`
                  : "(Bắt buộc nếu chưa lưu ở mục App của BM)"}
              </label>
              <input
                type="password"
                value={secretOverride}
                onChange={(e) => setSecretOverride(e.target.value)}
                placeholder={
                  currentApp?.has_app_secret
                    ? "Để trống để dùng App Secret đã lưu..."
                    : "Dán App Secret của Meta App..."
                }
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>

            {/* Scopes */}
            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-zinc-300">
                Quyền (Scopes) cấp cho Token
              </label>
              <div className="flex flex-wrap gap-2">
                {DEFAULT_SCOPES.map((sc) => {
                  const checked = selectedScopes.includes(sc);
                  return (
                    <label
                      key={sc}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] ${
                        checked
                          ? "border-indigo-500/60 bg-indigo-500/15 text-indigo-200"
                          : "border-zinc-800 bg-zinc-950 text-zinc-400"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleScope(sc)}
                        className="accent-indigo-500"
                      />
                      <span className="font-mono">{sc}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            {genMutation.isError && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                {(genMutation.error as Error).message}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
              >
                Hủy
              </button>
              <button
                type="button"
                disabled={genMutation.isPending || !selectedAppId || selectedScopes.length === 0}
                onClick={() => genMutation.mutate()}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {genMutation.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {genMutation.isPending ? "Đang tạo Token..." : "Gen Token ngay"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
