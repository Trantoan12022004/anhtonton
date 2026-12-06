import { AlertTriangle, CheckCircle2, Clock, ShieldOff, Users } from "lucide-react";
import type { AdminLicenseRecord } from "../types";

export type StatFilterKey = "all" | "pending" | "active" | "expiring" | "inactive";

interface DashboardStatsProps {
  licenses: AdminLicenseRecord[];
  activeFilter: StatFilterKey;
  onSelectFilter: (key: StatFilterKey) => void;
}

export function getDaysLeft(expiresAt: string): number | null {
  if (!expiresAt) return null;
  const dt = new Date(expiresAt);
  if (Number.isNaN(dt.getTime())) return null;
  const diff = dt.getTime() - Date.now();
  return diff > 0 ? Math.ceil(diff / (24 * 60 * 60 * 1000)) : 0;
}

export function DashboardStats({
  licenses,
  activeFilter,
  onSelectFilter,
}: DashboardStatsProps) {
  const pendingCount = licenses.filter(
    (l) => l.status === "pending" || Boolean(l.pending_renewal_plan),
  ).length;
  const activeCount = licenses.filter((l) => l.status === "active").length;
  const expiringCount = licenses.filter((l) => {
    if (l.status !== "active") return false;
    const d = getDaysLeft(l.expires_at);
    return d !== null && d <= 3;
  }).length;
  const inactiveCount = licenses.filter(
    (l) => l.status === "expired" || l.status === "revoked" || l.status === "rejected",
  ).length;

  const cards: Array<{
    key: StatFilterKey;
    label: string;
    value: number;
    icon: React.ReactNode;
    accent: string;
  }> = [
    {
      key: "all",
      label: "Tổng thiết bị",
      value: licenses.length,
      icon: <Users className="h-4 w-4 text-zinc-300" />,
      accent: "border-zinc-700/80",
    },
    {
      key: "pending",
      label: "Chờ duyệt / Gia hạn",
      value: pendingCount,
      icon: <Clock className="h-4 w-4 text-sky-400" />,
      accent: pendingCount > 0 ? "border-sky-500/50 bg-sky-950/20" : "border-zinc-800",
    },
    {
      key: "active",
      label: "Đang hoạt động",
      value: activeCount,
      icon: <CheckCircle2 className="h-4 w-4 text-emerald-400" />,
      accent: "border-emerald-500/30",
    },
    {
      key: "expiring",
      label: "Sắp hết hạn (≤ 3 ngày)",
      value: expiringCount,
      icon: <AlertTriangle className="h-4 w-4 text-amber-400" />,
      accent: expiringCount > 0 ? "border-amber-500/40" : "border-zinc-800",
    },
    {
      key: "inactive",
      label: "Hết hạn / Đã khóa",
      value: inactiveCount,
      icon: <ShieldOff className="h-4 w-4 text-rose-400" />,
      accent: "border-rose-500/30",
    },
  ];

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
      {cards.map((card) => {
        const selected = activeFilter === card.key;
        return (
          <button
            key={card.key}
            type="button"
            onClick={() => onSelectFilter(card.key)}
            className={`rounded-xl border bg-zinc-900/60 p-4 text-left transition hover:bg-zinc-900 ${
              selected ? "border-indigo-500 ring-1 ring-indigo-500/40" : card.accent
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="text-xs text-zinc-400">{card.label}</span>
              {card.icon}
            </div>
            <div className="mt-2 text-2xl font-bold text-white">{card.value}</div>
          </button>
        );
      })}
    </div>
  );
}
