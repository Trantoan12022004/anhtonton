import { useState } from "react";
import { Loader2, ShieldCheck, X } from "lucide-react";

interface AddBmConnectionModalProps {
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: {
    name?: string | null;
    access_token: string;
    business_id?: string | null;
  }) => void;
}

function normalizeBusinessIdInput(raw: string): string {
  const match = raw.match(/[?&#]business_id=(\d+)/i);
  if (match?.[1]) {
    return match[1];
  }
  return raw;
}

export function AddBmConnectionModal({
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: AddBmConnectionModalProps) {
  const [name, setName] = useState("");
  const [businessId, setBusinessId] = useState("");
  const [accessToken, setAccessToken] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken.trim()) return;
    onSubmit({
      name: name.trim() || null,
      access_token: accessToken.trim(),
      business_id: normalizeBusinessIdInput(businessId).trim() || null,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-emerald-400" />
            <h2 className="text-lg font-semibold text-white">
              Kết nối Business Manager (Admin System User)
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <p className="mt-1.5 text-xs text-zinc-400">
          Dùng Token của <strong>Người dùng hệ thống vai trò Quản trị viên (ADMIN)</strong> có quyền{" "}
          <code className="rounded bg-zinc-800 px-1 text-emerald-300">business_management</code>. Tab này hoạt động độc lập, không ảnh hưởng tới 2 tab kia.
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Tên gợi nhớ BM (tùy chọn)
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="VD: BM DRAMA 1"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Business ID (hoặc dán link URL Business Settings)
              </label>
              <input
                type="text"
                value={businessId}
                onChange={(e) => setBusinessId(normalizeBusinessIdInput(e.target.value))}
                placeholder="VD: 123456789012345"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-sm text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
              />
              <p className="mt-1 text-[11px] text-zinc-400">
                Lấy số sau <code className="text-zinc-300">?business_id=...</code> trên URL Cài đặt doanh nghiệp (<strong>không phải ID System User</strong>).
              </p>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Admin System User Access Token *
            </label>
            <textarea
              rows={4}
              required
              value={accessToken}
              onChange={(e) => setAccessToken(e.target.value)}
              placeholder="Dán System User Token (role ADMIN) vào đây..."
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={isSubmitting || !accessToken.trim()}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {isSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {isSubmitting ? "Đang xác thực & quét BM..." : "Kết nối & Quét BM"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
