import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Lock,
  ShieldAlert,
} from "lucide-react";
import type { PageEffectiveStatus } from "../types";

export function formatRemainingTime(minutes: number | null): string {
  if (minutes === null) return "Vô thời hạn";
  if (minutes < 60) return `còn ${minutes}p`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m > 0 ? `còn ${h}g ${m}p` : `còn ${h}g`;
}

export function formatCompactNumber(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString("vi-VN");
}

export function formatWatchSeconds(ms: number): string {
  if (!ms) return "0s";
  return `${(ms / 1000).toFixed(1)}s`;
}

export function openUrlInApp(url: string, title: string): void {
  if (window.desktopApi) {
    void window.desktopApi.openInAppBrowser(url, {
      title,
      width: 1080,
      height: 760,
    });
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

export function PageStatusBadge({ status }: { status: PageEffectiveStatus }) {
  const s = status.status;
  if (s === "ready") {
    return (
      <span
        title={`${status.active_token_count}/${status.total_enabled_token_count} Token hoạt động`}
        className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300"
      >
        <CheckCircle2 className="h-3 w-3" />
        Sẵn sàng ({status.active_token_count}/{status.total_enabled_token_count})
      </span>
    );
  }

  if (s === "partial_token_lock") {
    return (
      <span
        title={status.lock_reason ?? undefined}
        className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-medium text-amber-300"
      >
        <AlertTriangle className="h-3 w-3" />
        {status.active_token_count}/{status.total_enabled_token_count} Token sống
      </span>
    );
  }

  if (s === "locked_by_token") {
    return (
      <span
        title={status.lock_reason ?? undefined}
        className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-rose-300"
      >
        <ShieldAlert className="h-3 w-3" />
        Khóa do Token
      </span>
    );
  }

  if (s === "locked_manual") {
    return (
      <span
        title={status.lock_reason ?? undefined}
        className="inline-flex items-center gap-1 rounded-full bg-orange-500/20 px-2.5 py-0.5 text-[11px] font-medium text-orange-300"
      >
        <Lock className="h-3 w-3" />
        Khóa tay · {formatRemainingTime(status.remaining_minutes)}
      </span>
    );
  }

  if (s === "locked_post_cooldown") {
    return (
      <span
        title={status.lock_reason ?? undefined}
        className="inline-flex items-center gap-1 rounded-full bg-sky-500/20 px-2.5 py-0.5 text-[11px] font-medium text-sky-300"
      >
        <Clock className="h-3 w-3" />
        Nghỉ sau đăng · {formatRemainingTime(status.remaining_minutes)}
      </span>
    );
  }

  if (s === "locked_post_error") {
    return (
      <span
        title={status.lock_reason ?? undefined}
        className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-rose-300"
      >
        <ShieldAlert className="h-3 w-3" />
        Khóa lỗi đăng bài
      </span>
    );
  }

  return (
    <span
      title={status.lock_reason ?? undefined}
      className="inline-flex items-center gap-1 rounded-full bg-zinc-800 px-2.5 py-0.5 text-[11px] font-medium text-zinc-400"
    >
      <Lock className="h-3 w-3" />
      Chưa có Token bật
    </span>
  );
}
