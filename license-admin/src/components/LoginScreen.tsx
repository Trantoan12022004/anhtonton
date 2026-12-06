import { useState } from "react";
import { KeyRound, Link2, Loader2, ShieldCheck } from "lucide-react";
import { verifyAdminLogin } from "../api/adminApi";
import { DEFAULT_LICENSE_SHEET_URL } from "../config";
import type { AdminCredentials } from "../types";

interface LoginScreenProps {
  initialSheetUrl: string;
  onLoggedIn: (creds: AdminCredentials, remember: boolean) => void;
}

export function LoginScreen({ initialSheetUrl, onLoggedIn }: LoginScreenProps) {
  const [sheetUrl, setSheetUrl] = useState(initialSheetUrl || DEFAULT_LICENSE_SHEET_URL);
  const [passcode, setPasscode] = useState("");
  const [remember, setRemember] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!sheetUrl.trim() || !passcode.trim()) {
      setError("Vui lòng nhập đủ Google Apps Script Web App URL và Mật khẩu quản trị.");
      return;
    }
    setLoading(true);
    try {
      const creds: AdminCredentials = {
        sheetUrl: sheetUrl.trim(),
        passcode: passcode.trim(),
      };
      await verifyAdminLogin(creds);
      onLoggedIn(creds, remember);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập thất bại.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-zinc-950 p-4">
      <div className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6 shadow-2xl">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-white">AutoReel Studio Admin</h1>
            <p className="text-xs text-zinc-400">
              Cổng quản lý &amp; cấp bản quyền (Google Sheets Backend)
            </p>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <Link2 className="h-3.5 w-3.5 text-indigo-400" />
              Google Apps Script Web App URL
            </label>
            <input
              type="url"
              required
              value={sheetUrl}
              onChange={(e) => setSheetUrl(e.target.value)}
              placeholder="https://script.google.com/macros/s/.../exec"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
            />
          </div>

          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <KeyRound className="h-3.5 w-3.5 text-indigo-400" />
              Mật khẩu quản trị (ADMIN_PASSCODE)
            </label>
            <input
              type="password"
              required
              value={passcode}
              onChange={(e) => setPasscode(e.target.value)}
              placeholder="Nhập mật khẩu trong Apps Script..."
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
            />
          </div>

          <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-400">
            <input
              type="checkbox"
              checked={remember}
              onChange={(e) => setRemember(e.target.checked)}
              className="rounded border-zinc-700 bg-zinc-950 text-indigo-600"
            />
            Ghi nhớ phiên đăng nhập trên trình duyệt này
          </label>

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-50"
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {loading ? "Đang xác thực..." : "Đăng nhập quản trị"}
          </button>
        </form>
      </div>
    </div>
  );
}
