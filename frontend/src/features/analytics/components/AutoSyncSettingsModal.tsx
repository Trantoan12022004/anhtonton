import { useState } from "react";
import { Settings2, X, Zap } from "lucide-react";
import type { AnalyticsSettings, AnalyticsSettingsUpdate, SyncModeType } from "../types";

const INTERVAL_OPTIONS = [
  { label: "Mỗi 60 phút (Mặc định — Tối thiểu an toàn)", value: 60 },
  { label: "Mỗi 2 giờ (120 phút)", value: 120 },
  { label: "Mỗi 3 giờ (180 phút — Khuyến nghị)", value: 180 },
  { label: "Mỗi 6 giờ (360 phút)", value: 360 },
  { label: "Mỗi 12 giờ (720 phút)", value: 720 },
];

interface AutoSyncSettingsModalProps {
  settings: AnalyticsSettings;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: AnalyticsSettingsUpdate) => void;
}

export function AutoSyncSettingsModal({
  settings,
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: AutoSyncSettingsModalProps) {
  const [autoEnabled, setAutoEnabled] = useState(settings.auto_sync_enabled);
  const [intervalMinutes, setIntervalMinutes] = useState(
    Math.max(60, settings.sync_interval_minutes),
  );
  const [reelsLimit, setReelsLimit] = useState(settings.reels_limit_per_page);
  const [defaultSyncMode, setDefaultSyncMode] = useState<SyncModeType>(
    settings.default_sync_mode === "full" ? "full" : "fast",
  );
  const [perTokenConcurrency, setPerTokenConcurrency] = useState(
    Math.min(4, Math.max(1, settings.sync_per_token_concurrency ?? 2)),
  );

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit({
      auto_sync_enabled: autoEnabled,
      sync_interval_minutes: Math.max(60, intervalMinutes),
      reels_limit_per_page: Math.min(100, Math.max(10, reelsLimit)),
      default_sync_mode: defaultSyncMode,
      sync_per_token_concurrency: Math.min(4, Math.max(1, perTokenConcurrency)),
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Settings2 className="h-5 w-5 text-indigo-400" />
            <h2 className="text-lg font-semibold text-white">Cấu hình Tự động cập nhật</h2>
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
          <label className="flex cursor-pointer items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950 p-3.5">
            <div>
              <div className="text-sm font-medium text-white">Tự động cập nhật định kỳ</div>
              <div className="text-xs text-zinc-400">
                Tự quét số liệu &amp; lưu snapshot nuôi biểu đồ tăng trưởng view.
              </div>
            </div>
            <input
              type="checkbox"
              checked={autoEnabled}
              onChange={(e) => setAutoEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-600 bg-zinc-900 text-indigo-600"
            />
          </label>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Chu kỳ tự động đồng bộ
            </label>
            <select
              value={intervalMinutes}
              onChange={(e) => setIntervalMinutes(Number(e.target.value))}
              disabled={!autoEnabled}
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white disabled:opacity-50 focus:border-indigo-500 focus:outline-none"
            >
              {INTERVAL_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              Chế độ quét thông số mặc định
            </label>
            <div className="mt-1.5 grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setDefaultSyncMode("fast")}
                className={`rounded-xl border p-2.5 text-left transition ${
                  defaultSyncMode === "fast"
                    ? "border-indigo-500 bg-indigo-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="text-xs font-semibold">Quét nhanh (Khuyên dùng)</div>
                <div className="mt-0.5 text-[10px] text-zinc-400">
                  1 API/Page: Views, Followers, Likes, Comments, Shares (~15–35s / 200 Page).
                </div>
              </button>
              <button
                type="button"
                onClick={() => setDefaultSyncMode("full")}
                className={`rounded-xl border p-2.5 text-left transition ${
                  defaultSyncMode === "full"
                    ? "border-emerald-500 bg-emerald-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="text-xs font-semibold">Quét đầy đủ</div>
                <div className="mt-0.5 text-[10px] text-zinc-400">
                  Lấy thêm Watch Time, Replays, Thumbnail &amp; lưu snapshot biểu đồ 24h.
                </div>
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Số bài Reels quét mỗi Page (10–100)
              </label>
              <input
                type="number"
                min={10}
                max={100}
                value={reelsLimit}
                onChange={(e) => setReelsLimit(Number(e.target.value) || 30)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Luồng quét song song / Token (1–4)
              </label>
              <select
                value={perTokenConcurrency}
                onChange={(e) => setPerTokenConcurrency(Number(e.target.value) || 2)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              >
                <option value={1}>1 luồng/Token (Siêu êm)</option>
                <option value={2}>2 luồng/Token (Khuyên dùng)</option>
                <option value={3}>3 luồng/Token (Nhanh)</option>
                <option value={4}>4 luồng/Token (Tối đa)</option>
              </select>
            </div>
          </div>
          <p className="text-[11px] text-zinc-500">
            Mỗi Token quét song song độc lập (VD: 5 Token × 2 luồng = 10 Page cùng lúc) và vẫn có MetaRateGuard tự ngắt từng Token nếu Usage &gt; 70%.
          </p>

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
              disabled={isSubmitting}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {isSubmitting ? "Đang lưu..." : "Lưu cấu hình"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
