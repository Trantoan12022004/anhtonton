import { CalendarCheck2, Repeat } from "lucide-react";
import type { TokenDistributionMode } from "../types";

interface TokenDistributionModePickerProps {
  value: TokenDistributionMode;
  onChange: (mode: "daily_single_token" | "round_robin") => void;
  compact?: boolean;
  label?: string;
}

export function TokenDistributionModePicker({
  value,
  onChange,
  compact = false,
  label = "Chế độ chọn Token đăng bài",
}: TokenDistributionModePickerProps) {
  const isDaily = value === "daily_single_token";
  const isRoundRobin = !isDaily;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-300">
        <Repeat className="h-3.5 w-3.5 text-amber-400" />
        <span>{label}</span>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        <button
          type="button"
          onClick={() => onChange("daily_single_token")}
          className={`rounded-lg border text-left transition ${compact ? "p-2.5" : "p-3"} ${
            isDaily
              ? "border-amber-500 bg-amber-500/15 text-white ring-1 ring-amber-500/30"
              : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
          }`}
        >
          <div className="flex items-center justify-between gap-1.5 text-xs font-semibold">
            <span className="inline-flex items-center gap-1.5">
              <CalendarCheck2 className="h-3.5 w-3.5 shrink-0 text-amber-400" />
              Chọn 1 Token chưa đăng trong ngày
            </span>
            <span className="shrink-0 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
              GMT+7
            </span>
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-zinc-400">
            Cả đợt chỉ dùng <strong>1 Token chưa đăng hôm nay</strong> (ưu tiên Token nghỉ lâu nhất), chỉ back sang Token còn sống khi lỗi.
          </p>
        </button>

        <button
          type="button"
          onClick={() => onChange("round_robin")}
          className={`rounded-lg border text-left transition ${compact ? "p-2.5" : "p-3"} ${
            isRoundRobin
              ? "border-emerald-500 bg-emerald-500/15 text-white ring-1 ring-emerald-500/30"
              : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
          }`}
        >
          <div className="flex items-center justify-between gap-1.5 text-xs font-semibold">
            <span className="inline-flex items-center gap-1.5">
              <Repeat className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
              Chia đều cho các Token
            </span>
            <span className="shrink-0 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300">
              Round-Robin
            </span>
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-zinc-400">
            Tự chia đều số bài xen kẽ cho toàn bộ các Token đang sống của nhóm Page trong cùng một đợt đăng.
          </p>
        </button>
      </div>
    </div>
  );
}
