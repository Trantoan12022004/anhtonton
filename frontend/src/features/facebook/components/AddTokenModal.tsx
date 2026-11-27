import { useState } from "react";
import { KeyRound, ShieldCheck, X } from "lucide-react";
import type { TokenCreatePayload, TokenGroup } from "../types";

interface AddTokenModalProps {
  groups: TokenGroup[];
  defaultGroupId: number | null;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: TokenCreatePayload) => void;
}

export function AddTokenModal({
  groups,
  defaultGroupId,
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: AddTokenModalProps) {
  const [name, setName] = useState("");
  const [appLabel, setAppLabel] = useState("");
  const [groupId, setGroupId] = useState<string>(
    defaultGroupId !== null ? String(defaultGroupId) : "",
  );
  const [accessToken, setAccessToken] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !accessToken.trim()) return;
    onSubmit({
      name: name.trim(),
      app_label: appLabel.trim() || null,
      group_id: groupId ? Number(groupId) : null,
      access_token: accessToken.trim(),
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="h-5 w-5 text-indigo-400" />
            <h2 className="text-lg font-semibold text-white">
              Thêm System User Token (BM)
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
          Sau khi bấm lưu, hệ thống sẽ tự động xác thực Token qua Meta Graph API và quét toàn bộ Fanpage được gán cho Người dùng hệ thống này.
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Tên gợi nhớ Token *
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="VD: Chiều - Cụm 1"
                required
                autoFocus
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Nhãn Meta App (tùy chọn)
              </label>
              <input
                type="text"
                value={appLabel}
                onChange={(e) => setAppLabel(e.target.value)}
                placeholder="VD: App Chiều"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Thuộc Nhóm Ca
            </label>
            <select
              value={groupId}
              onChange={(e) => setGroupId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
            >
              <option value="">Chưa phân nhóm</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.token_count} token)
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              System User Access Token *
            </label>
            <textarea
              value={accessToken}
              onChange={(e) => setAccessToken(e.target.value)}
              rows={4}
              required
              placeholder="Dán mã truy cập tạo từ BM -> Người dùng hệ thống -> Tạo mã..."
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
            <div className="mt-1.5 flex items-center gap-1.5 text-[11px] text-emerald-400/90">
              <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
              <span>
                Token và Page Access Token được mã hóa cục bộ trên Windows trước khi lưu xuống SQLite.
              </span>
            </div>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={isSubmitting || !name.trim() || !accessToken.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {isSubmitting ? "Đang xác thực & quét Page..." : "Thêm & Tự động quét Page"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
