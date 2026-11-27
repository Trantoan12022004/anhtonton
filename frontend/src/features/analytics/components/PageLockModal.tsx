import { useState } from "react";
import { Lock, X } from "lucide-react";

const HOUR_PRESETS = [
  { label: "1 giờ", value: 1 },
  { label: "3 giờ", value: 3 },
  { label: "6 giờ", value: 6 },
  { label: "12 giờ", value: 12 },
  { label: "24 giờ", value: 24 },
  { label: "72 giờ", value: 72 },
];

interface PageLockModalProps {
  title: string;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (durationHours: number | null, reason: string | null) => void;
}

export function PageLockModal({
  title,
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: PageLockModalProps) {
  const [indefinite, setIndefinite] = useState(false);
  const [hours, setHours] = useState<string>("6");
  const [reason, setReason] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsedHours = indefinite ? null : Math.max(0.5, Number(hours) || 1);
    onSubmit(parsedHours, reason.trim() || null);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Lock className="h-5 w-5 text-orange-400" />
            <h2 className="text-lg font-semibold text-white">{title}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <p className="mt-1 text-xs text-zinc-400">
          Page bị khóa thủ công sẽ tạm dừng đăng bài cho đến khi hết giờ hoặc bạn bấm Mở khóa thủ công.
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Chọn nhanh thời gian khóa
            </label>
            <div className="mt-2 grid grid-cols-3 gap-2">
              {HOUR_PRESETS.map((p) => {
                const active = !indefinite && Number(hours) === p.value;
                return (
                  <button
                    key={p.value}
                    type="button"
                    onClick={() => {
                      setIndefinite(false);
                      setHours(String(p.value));
                    }}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                      active
                        ? "border-orange-500 bg-orange-500/20 text-orange-200"
                        : "border-zinc-700 bg-zinc-950 text-zinc-300 hover:bg-zinc-800"
                    }`}
                  >
                    {p.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex items-center justify-between gap-3">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={indefinite}
                onChange={(e) => setIndefinite(e.target.checked)}
              />
              <span>Khóa vô thời hạn (chờ mở tay)</span>
            </label>

            {!indefinite && (
              <div className="flex items-center gap-1.5 text-xs text-zinc-300">
                <span>Tùy chỉnh:</span>
                <input
                  type="number"
                  min={0.5}
                  max={720}
                  step={0.5}
                  value={hours}
                  onChange={(e) => setHours(e.target.value)}
                  className="w-20 rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1 text-center text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
                <span>giờ</span>
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Lý do khóa (tùy chọn)
            </label>
            <input
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="VD: Tạm nghỉ để chỉnh kịch bản / tránh spam"
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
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
              className="rounded-lg bg-orange-600 px-4 py-2 text-sm font-medium text-white hover:bg-orange-500 disabled:opacity-50"
            >
              {isSubmitting ? "Đang khóa..." : "Xác nhận khóa"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
