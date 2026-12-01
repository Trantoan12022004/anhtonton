import { useState } from "react";
import { Settings2, X } from "lucide-react";
import type { AnalyticsSettings, AnalyticsSettingsUpdate } from "../types";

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

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit({
      auto_sync_enabled: autoEnabled,
      sync_interval_minutes: Math.max(60, intervalMinutes),
      reels_limit_per_page: Math.min(100, Math.max(10, reelsLimit)),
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
            <label className="block text-xs font-medium text-zinc-300">
              Số bài Reels mới nhất quét mỗi Page (10 – 100)
            </label>
            <input
              type="number"
              min={10}
              max={100}
              value={reelsLimit}
              onChange={(e) => setReelsLimit(Number(e.target.value) || 30)}
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-zinc-500">
              Mặc định 30 bài giúp quét nhanh và tiết kiệm giới hạn gọi Meta API.
            </p>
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
