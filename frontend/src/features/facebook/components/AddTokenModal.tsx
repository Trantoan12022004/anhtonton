import { useState } from "react";
import { KeyRound, ShieldCheck, X } from "lucide-react";
import type { TokenCreatePayload } from "../types";

interface AddTokenModalProps {
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: TokenCreatePayload) => void;
}

export function AddTokenModal({
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: AddTokenModalProps) {
  const [name, setName] = useState("");
  const [appLabel, setAppLabel] = useState("");
  const [accessToken, setAccessToken] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !accessToken.trim()) return;
    onSubmit({
      name: name.trim(),
      app_label: appLabel.trim() || null,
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
          Sau khi bấm lưu, hệ thống sẽ tự xác thực Token và quét danh sách Fanpage. Nếu Page đã có Token trước đó, Token mới sẽ tự xếp làm <strong className="text-zinc-200">Dự phòng (#2, #3...)</strong> và bạn có thể đổi thứ tự ưu tiên bất kỳ lúc nào.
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
                placeholder="VD: Token Chính 1 / Dự phòng A"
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
                placeholder="VD: App BM Chính"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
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
                Token được lưu cục bộ trên máy và tự động ẩn khi hiển thị trên giao diện.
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
