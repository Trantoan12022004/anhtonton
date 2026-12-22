import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  Clapperboard,
  Clock,
  Copy,
  Cpu,
  Crown,
  Film,
  KeyRound,
  Loader2,
  Lock,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  WifiOff,
} from "lucide-react";
import { fetchLicensePlans, submitLicenseRequest } from "./api";
import {
  TIER_BADGE_META,
  formatLimitLabel,
  formatVnd,
  parseVndAmount,
  type LicenseEntitlements,
  type LicensePlan,
  type LicenseStatus,
  type LicenseTier,
} from "./types";

interface LicenseModuleProps {
  statusData: LicenseStatus | null;
  isRefreshing: boolean;
  loadError: string | null;
  onRefresh: () => Promise<LicenseStatus | undefined>;
  onStatusUpdated: (next: LicenseStatus) => void;
  onOpenContentTab?: () => void;
  onOpenMediaTab?: () => void;
}

type BillingCycle = "30d" | "90d" | "180d";

const CYCLE_DAYS: Record<BillingCycle, number> = {
  "30d": 30,
  "90d": 90,
  "180d": 180,
};

const TIER_ORDER: LicenseTier[] = ["trial", "basic", "pro", "studio"];

const TIER_CARD_TAGLINE: Record<LicenseTier, string> = {
  trial: "Dùng thử nhanh 24h trước khi đăng ký chính thức",
  basic: "Cho cá nhân & người mới bắt đầu xây kênh",
  pro: "Cho người chạy nhiều page & cần tốc độ cao",
  studio: "Cho dàn page lớn, render không giới hạn",
};

const FALLBACK_ENTITLEMENTS: Record<LicenseTier, LicenseEntitlements> = {
  trial: {
    auto_reels_daily_limit: 5,
    auto_reels_max_urls_per_job: 3,
    auto_reels_max_presets_per_job: 1,
    max_concurrency: 1,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: false,
    allow_full_features: false,
    stories_daily_limit: 5,
    offline_grace_hours: 0,
  },
  basic: {
    auto_reels_daily_limit: 50,
    auto_reels_max_urls_per_job: 8,
    auto_reels_max_presets_per_job: 2,
    max_concurrency: 2,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: true,
    allow_full_features: false,
    stories_daily_limit: 50,
    offline_grace_hours: 24,
  },
  pro: {
    auto_reels_daily_limit: 150,
    auto_reels_max_urls_per_job: 20,
    auto_reels_max_presets_per_job: 5,
    max_concurrency: 5,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: true,
    allow_full_features: false,
    stories_daily_limit: 150,
    offline_grace_hours: 48,
  },
  studio: {
    auto_reels_daily_limit: -1,
    auto_reels_max_urls_per_job: -1,
    auto_reels_max_presets_per_job: -1,
    max_concurrency: 8,
    allow_enhance_hd_fast: true,
    allow_ai_subtitles: true,
    allow_full_features: true,
    stories_daily_limit: -1,
    offline_grace_hours: 72,
  },
};

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function getPercent(used: number, limit: number): number {
  if (limit < 0) return 0;
  if (limit === 0) return 100;
  return Math.min(100, Math.round((used / limit) * 100));
}

function findPlanForTierAndCycle(
  plans: LicensePlan[],
  tier: LicenseTier,
  cycle: BillingCycle,
): LicensePlan | null {
  const tierPlans = plans.filter((p) => p.tier === tier);
  if (tierPlans.length === 0) return null;
  if (tier === "trial") {
    return tierPlans[0];
  }
  const targetDays = CYCLE_DAYS[cycle];
  const exact = tierPlans.find((p) => p.duration_days === targetDays);
  if (exact) return exact;
  return (
    tierPlans.slice().sort((a, b) => Math.abs(a.duration_days - targetDays) - Math.abs(b.duration_days - targetDays))[0] ??
    tierPlans[0]
  );
}

interface PricingBreakdown {
  totalLabel: string;
  monthlyLabel: string;
  originalTotalLabel: string | null;
  savedLabel: string | null;
  discountPercent: number | null;
}

function computePricingBreakdown(
  plan: LicensePlan | null,
  baseMonthlyPlan: LicensePlan | null,
  cycle: BillingCycle,
  tier: LicenseTier,
): PricingBreakdown {
  if (!plan) {
    return {
      totalLabel: tier === "trial" ? "Miễn phí" : "Liên hệ",
      monthlyLabel: tier === "trial" ? "Miễn phí" : "Liên hệ",
      originalTotalLabel: null,
      savedLabel: null,
      discountPercent: null,
    };
  }
  const totalVnd = parseVndAmount(plan.price_label);
  if (tier === "trial" || totalVnd === 0) {
    return {
      totalLabel: plan.price_label || "Miễn phí",
      monthlyLabel: plan.price_label || "Miễn phí",
      originalTotalLabel: null,
      savedLabel: null,
      discountPercent: null,
    };
  }
  if (totalVnd === null) {
    return {
      totalLabel: plan.price_label || "Liên hệ",
      monthlyLabel: plan.price_label || "Liên hệ",
      originalTotalLabel: null,
      savedLabel: null,
      discountPercent: null,
    };
  }

  const months = Math.max(1, Math.round(plan.duration_days / 30));
  if (cycle === "30d" || months <= 1) {
    return {
      totalLabel: formatVnd(totalVnd),
      monthlyLabel: formatVnd(totalVnd),
      originalTotalLabel: null,
      savedLabel: null,
      discountPercent: null,
    };
  }

  const perMonthVnd = Math.round(totalVnd / months);
  const baseMonthlyVnd = parseVndAmount(baseMonthlyPlan?.price_label);
  if (baseMonthlyVnd && baseMonthlyVnd * months > totalVnd) {
    const originalTotal = baseMonthlyVnd * months;
    const saved = originalTotal - totalVnd;
    const pct = Math.round((saved / originalTotal) * 100);
    return {
      totalLabel: formatVnd(totalVnd),
      monthlyLabel: formatVnd(perMonthVnd),
      originalTotalLabel: formatVnd(originalTotal),
      savedLabel: formatVnd(saved),
      discountPercent: pct > 0 ? pct : null,
    };
  }

  return {
    totalLabel: formatVnd(totalVnd),
    monthlyLabel: formatVnd(perMonthVnd),
    originalTotalLabel: null,
    savedLabel: null,
    discountPercent: null,
  };
}

interface ComparisonFeatureItem {
  label: string;
  unlocked: boolean;
  highlight?: boolean;
}

function buildTierFeatures(tier: LicenseTier, ent: LicenseEntitlements): ComparisonFeatureItem[] {
  const isProOrStudio = tier === "pro" || tier === "studio";
  const isStudio = tier === "studio";
  const isTrial = tier === "trial";

  return [
    {
      label: `Auto Reels ${
        ent.auto_reels_max_urls_per_job < 0
          ? "không giới hạn link/job"
          : `tối đa ${ent.auto_reels_max_urls_per_job} link/1 job`
      } & ${
        ent.auto_reels_max_presets_per_job < 0
          ? "không giới hạn Preset/Reels"
          : `${ent.auto_reels_max_presets_per_job} Preset/Reels`
      }`,
      unlocked: !isTrial,
      highlight: isProOrStudio,
    },
    {
      label: isTrial
        ? "Chạy đa luồng song song tốc độ cao (2–8 luồng)"
        : `Chạy song song tối đa ${ent.max_concurrency} luồng cùng lúc`,
      unlocked: !isTrial,
      highlight: isStudio || tier === "pro",
    },
    {
      label: isStudio
        ? "Gỡ mọi giới hạn ngày, job, Preset & mở tối đa 8 luồng"
        : "Không giới hạn sản lượng Auto Reels & Đăng Truyện mỗi ngày",
      unlocked: isStudio,
      highlight: isStudio,
    },
    {
      label:
        "Mở khóa Bản Full (Option 1, Kiểu 2, Fanpage Analytics, Token/BM, Auto Post, Proxy, Cài đặt)",
      unlocked: isStudio && Boolean(ent.allow_full_features ?? isStudio),
      highlight: isStudio && Boolean(ent.allow_full_features ?? isStudio),
    },
    {
      label: "AI Phụ đề tiếng Anh offline (Whisper)",
      unlocked: ent.allow_ai_subtitles,
    },
    {
      label: "Làm nét HD Nhanh (FFmpeg) & 45 Filter CapCut",
      unlocked: ent.allow_enhance_hd_fast,
    },
    {
      label:
        ent.stories_daily_limit < 0
          ? "Đăng Truyện không giới hạn số truyện/ngày"
          : `Đăng Truyện tối đa ${ent.stories_daily_limit} truyện/ngày`,
      unlocked: true,
    },
    {
      label: "Tạm dừng êm / Lưu state · Kho Content & Xuất Excel / Bundle",
      unlocked: true,
    },
  ];
}

export function LicenseModule({
  statusData,
  isRefreshing,
  loadError,
  onRefresh,
  onStatusUpdated,
  onOpenContentTab,
  onOpenMediaTab,
}: LicenseModuleProps) {
  // Mặc định mở sẵn 6 tháng (giống ảnh 1) để làm nổi bật ưu đãi dài hạn
  const [billingCycle, setBillingCycle] = useState<BillingCycle>("180d");
  const [selectedPlanCode, setSelectedPlanCode] = useState<string>("studio_180d");
  const [userName, setUserName] = useState<string>("");
  const [contact, setContact] = useState<string>("");
  const [userNote, setUserNote] = useState<string>("");
  const [copiedId, setCopiedId] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const plansQuery = useQuery({
    queryKey: ["license-plans"],
    queryFn: fetchLicensePlans,
    staleTime: 60_000,
  });

  const plans = plansQuery.data?.plans ?? [];

  useEffect(() => {
    if (plans.length > 0 && !plans.some((p) => p.plan_code === selectedPlanCode)) {
      const preferred =
        findPlanForTierAndCycle(plans, "studio", billingCycle) ??
        findPlanForTierAndCycle(plans, "basic", billingCycle) ??
        plans[0];
      if (preferred) {
        setSelectedPlanCode(preferred.plan_code);
      }
    }
  }, [plans, selectedPlanCode, billingCycle]);

  useEffect(() => {
    if (!statusData) return;
    if (!userName && statusData.user_name) setUserName(statusData.user_name);
    if (!contact && statusData.contact) setContact(statusData.contact);
    if (!userNote && statusData.user_note) setUserNote(statusData.user_note);
  }, [statusData, userName, contact, userNote]);

  const maxDiscountByCycle = useMemo(() => {
    const calcMax = (cycle: BillingCycle, fallbackPct: number): number => {
      let best = 0;
      for (const tier of ["basic", "pro", "studio"] as LicenseTier[]) {
        const base30 = findPlanForTierAndCycle(plans, tier, "30d");
        const pCycle = findPlanForTierAndCycle(plans, tier, cycle);
        const bd = computePricingBreakdown(pCycle, base30, cycle, tier);
        if (bd.discountPercent && bd.discountPercent > best) {
          best = bd.discountPercent;
        }
      }
      return best > 0 ? best : fallbackPct;
    };
    return {
      "90d": calcMax("90d", 25),
      "180d": calcMax("180d", 40),
    };
  }, [plans]);

  const handleCycleChange = (nextCycle: BillingCycle) => {
    setBillingCycle(nextCycle);
    const curPlan = plans.find((p) => p.plan_code === selectedPlanCode);
    const curTier: LicenseTier = curPlan?.tier ?? "studio";
    if (curTier === "trial") return;
    const mapped = findPlanForTierAndCycle(plans, curTier, nextCycle);
    if (mapped) {
      setSelectedPlanCode(mapped.plan_code);
    }
  };

  const requestMutation = useMutation({
    mutationFn: submitLicenseRequest,
    onSuccess: (updated) => {
      onStatusUpdated(updated);
      setFeedback({
        tone: "ok",
        text:
          updated.message ||
          "Đã gửi yêu cầu kích hoạt tới Admin. Ứng dụng sẽ tự kiểm tra mỗi 15 giây và tự động mở khóa khi được duyệt.",
      });
    },
    onError: (err: Error) => {
      setFeedback({ tone: "error", text: err.message });
    },
  });

  const handleCopyMachineId = async () => {
    if (!statusData?.machine_id) return;
    await navigator.clipboard.writeText(statusData.machine_id);
    setCopiedId(true);
    window.setTimeout(() => setCopiedId(false), 1800);
  };

  const handleManualRefresh = async () => {
    setFeedback(null);
    try {
      const fresh = await onRefresh();
      if (fresh?.is_unlocked) {
        setFeedback({
          tone: "ok",
          text: `Bản quyền đang hoạt động${fresh.days_remaining != null ? ` (còn ${fresh.days_remaining} ngày)` : ""}.`,
        });
      } else if (fresh?.status === "pending") {
        setFeedback({
          tone: "ok",
          text: "Yêu cầu vẫn đang chờ Admin duyệt. Vui lòng đợi trong giây lát.",
        });
      } else if (fresh?.message) {
        setFeedback({ tone: "error", text: fresh.message });
      }
    } catch (err) {
      setFeedback({
        tone: "error",
        text: err instanceof Error ? err.message : "Không thể kiểm tra trạng thái bản quyền.",
      });
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    if (!userName.trim() || !contact.trim()) {
      setFeedback({
        tone: "error",
        text: "Vui lòng nhập đầy đủ Tên người dùng và Zalo / SĐT liên hệ.",
      });
      return;
    }
    requestMutation.mutate({
      plan_code: selectedPlanCode,
      user_name: userName.trim(),
      contact: contact.trim(),
      user_note: userNote.trim() || undefined,
    });
  };

  const status = statusData?.status ?? "unlicensed";
  const isUnlocked = Boolean(statusData?.is_unlocked);
  const isPending = status === "pending";
  const isActive = status === "active" && isUnlocked;
  const hasPendingRenewal = Boolean(statusData?.pending_renewal_plan);
  const currentTier: LicenseTier = (statusData?.tier as LicenseTier) || "trial";
  const currentTierMeta = TIER_BADGE_META[currentTier] ?? TIER_BADGE_META.basic;
  const ent = statusData?.entitlements ?? null;
  const usage = statusData?.usage_today ?? null;

  const selectedPlan = plans.find((p) => p.plan_code === selectedPlanCode) ?? plans[0] ?? null;

  const reelsUsed = usage?.auto_reels_links ?? 0;
  const reelsLimit = ent?.auto_reels_daily_limit ?? -1;
  const reelsPct = getPercent(reelsUsed, reelsLimit);

  const storiesUsed = usage?.stories_scraped ?? 0;
  const storiesLimit = ent?.stories_daily_limit ?? -1;
  const storiesPct = getPercent(storiesUsed, storiesLimit);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <div
              className={`flex h-9 w-9 items-center justify-center rounded-xl ${
                isUnlocked
                  ? "bg-emerald-500/20 text-emerald-300"
                  : isPending
                    ? "bg-sky-500/20 text-sky-300"
                    : "bg-amber-500/20 text-amber-300"
              }`}
            >
              {isUnlocked ? (
                <ShieldCheck className="h-5 w-5" />
              ) : isPending ? (
                <Clock className="h-5 w-5" />
              ) : (
                <Lock className="h-5 w-5" />
              )}
            </div>
            <div>
              <h1 className="text-2xl font-semibold tracking-tight text-white">
                Bản quyền &amp; Bảng giá gói
              </h1>
              <p className="text-xs text-zinc-400">
                {isUnlocked
                  ? "Thiết bị này đã được kích hoạt bản quyền hợp lệ."
                  : "Ứng dụng đang ở chế độ khóa. Vui lòng chọn gói phù hợp và gửi yêu cầu để Admin kích hoạt."}
              </p>
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={() => void handleManualRefresh()}
          disabled={isRefreshing}
          className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`} />
          Kiểm tra trạng thái ngay
        </button>
      </div>

      {/* Status Hero Banner */}
      <div
        className={`rounded-2xl border p-5 ${
          isActive
            ? "border-emerald-500/35 bg-gradient-to-r from-emerald-950/40 via-zinc-900/80 to-zinc-900/80"
            : isPending
              ? "border-sky-500/35 bg-gradient-to-r from-sky-950/40 via-zinc-900/80 to-zinc-900/80"
              : status === "revoked" || status === "rejected" || statusData?.clock_tampered
                ? "border-rose-500/40 bg-gradient-to-r from-rose-950/40 via-zinc-900/80 to-zinc-900/80"
                : "border-amber-500/35 bg-gradient-to-r from-amber-950/35 via-zinc-900/80 to-zinc-900/80"
        }`}
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  isActive
                    ? "bg-emerald-500/20 text-emerald-300"
                    : isPending
                      ? "bg-sky-500/20 text-sky-300"
                      : status === "expired"
                        ? "bg-amber-500/20 text-amber-300"
                        : status === "revoked" || status === "rejected"
                          ? "bg-rose-500/20 text-rose-300"
                          : "bg-zinc-800 text-zinc-300"
                }`}
              >
                {isActive
                  ? "ĐÃ KÍCH HOẠT"
                  : isPending
                    ? "ĐANG CHỜ ADMIN DUYỆT"
                    : status === "expired"
                      ? "ĐÃ HẾT HẠN"
                      : status === "revoked"
                        ? "ĐÃ THU HỒI / KHÓA"
                        : status === "rejected"
                          ? "YÊU CẦU BỊ TỪ CHỐI"
                          : "CHƯA KÍCH HOẠT"}
              </span>

              {(isActive || status === "pending" || status === "expired") && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${currentTierMeta.badgeCls}`}
                >
                  <Crown className="h-3 w-3" />
                  Hạng {currentTierMeta.label}
                </span>
              )}

              {isActive && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                    statusData?.full_features_enabled
                      ? "border-fuchsia-500/40 bg-fuchsia-500/20 text-fuchsia-200"
                      : "border-zinc-700 bg-zinc-800/80 text-zinc-300"
                  }`}
                >
                  <Sparkles className="h-3 w-3" />
                  {statusData?.full_features_enabled ? "Chế độ: Bản Full" : "Chế độ: Bản Lite"}
                </span>
              )}

              {isActive && statusData?.days_remaining != null && (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                    statusData.days_remaining <= 3
                      ? "bg-amber-500/20 text-amber-300"
                      : "bg-indigo-500/20 text-indigo-300"
                  }`}
                >
                  Còn {statusData.days_remaining} ngày
                </span>
              )}

              {statusData?.offline_grace_active && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-medium text-amber-200">
                  <WifiOff className="h-3 w-3" />
                  Đang dùng ngoại tuyến dự phòng
                </span>
              )}
            </div>

            <div className="text-sm font-medium text-white">
              {isActive
                ? `Gói hiện tại: ${statusData?.plan_name || statusData?.plan_code || "Bản quyền hoạt động"} — Hết hạn lúc ${formatDateTime(statusData?.expires_at)}`
                : isPending
                  ? `Đã gửi yêu cầu kích hoạt gói ${statusData?.plan_name || "30 ngày"} lúc ${formatDateTime(statusData?.requested_at)}. Ứng dụng tự động kiểm tra mỗi 15 giây và sẽ mở khóa ngay khi Admin duyệt.`
                  : status === "expired"
                    ? `Bản quyền đã hết hạn lúc ${formatDateTime(statusData?.expires_at)}. Vui lòng chọn gói bên dưới để gửi yêu cầu gia hạn.`
                    : status === "revoked"
                      ? "Bản quyền của máy này đã bị Admin tạm khóa hoặc thu hồi."
                      : status === "rejected"
                        ? "Yêu cầu kích hoạt trước đó đã bị từ chối. Bạn có thể kiểm tra ghi chú từ Admin và gửi lại yêu cầu."
                        : "Các tab Content và Media Studio đang được khóa cho đến khi máy này được Admin cấp bản quyền."}
            </div>

            {statusData?.admin_note && (
              <div className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-zinc-700/80 bg-zinc-950/70 px-3 py-1.5 text-xs text-zinc-200">
                <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                <span>
                  <strong>Ghi chú từ Admin:</strong> {statusData.admin_note}
                </span>
              </div>
            )}

            {hasPendingRenewal && (
              <div className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/10 px-3 py-1.5 text-xs text-sky-200">
                <Clock className="h-3.5 w-3.5 shrink-0 text-sky-400" />
                <span>
                  Đang có yêu cầu gia hạn / nâng cấp lên <strong>{statusData?.pending_renewal_plan}</strong> (
                  {statusData?.pending_renewal_days} ngày, gửi lúc{" "}
                  {formatDateTime(statusData?.pending_renewal_at)}) — đang chờ Admin duyệt.
                </span>
              </div>
            )}
          </div>

          {isUnlocked && (onOpenContentTab || onOpenMediaTab) && (
            <div className="flex flex-wrap items-center gap-2">
              {onOpenContentTab && (
                <button
                  type="button"
                  onClick={onOpenContentTab}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
                >
                  <Clapperboard className="h-3.5 w-3.5" />
                  Mở Tab Content
                </button>
              )}
              {onOpenMediaTab && (
                <button
                  type="button"
                  onClick={onOpenMediaTab}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
                >
                  <Film className="h-3.5 w-3.5" />
                  Mở Media Studio
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Quota & Entitlements Card */}
      {ent && isUnlocked && (
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white">
                Quyền lợi &amp; Lưu lượng sử dụng hôm nay ({usage?.date_vn || "Hôm nay · UTC+7"})
              </h2>
              <p className="text-[11px] text-zinc-400">
                Hạn mức ngày tự động làm mới vào 00:00 mỗi ngày theo giờ Việt Nam.
              </p>
            </div>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${currentTierMeta.badgeCls}`}>
              Gói {currentTierMeta.label} · {ent.max_concurrency} luồng tối đa
            </span>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-zinc-800/80 bg-zinc-950/60 p-3.5 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="flex items-center gap-1.5 font-medium text-zinc-200">
                  <Sparkles className="h-3.5 w-3.5 text-amber-400" />
                  Auto Reels hôm nay
                </span>
                <span className="font-mono font-semibold text-white">
                  {reelsUsed} / {reelsLimit < 0 ? "∞" : reelsLimit} link
                </span>
              </div>
              {reelsLimit >= 0 ? (
                <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className={`h-full rounded-full transition-all ${
                      reelsPct >= 95
                        ? "bg-rose-500"
                        : reelsPct >= 70
                          ? "bg-amber-500"
                          : "bg-emerald-500"
                    }`}
                    style={{ width: `${reelsPct}%` }}
                  />
                </div>
              ) : (
                <div className="text-[11px] text-fuchsia-300">Không giới hạn link Auto Reels mỗi ngày</div>
              )}
              <div className="flex flex-wrap gap-3 pt-1 text-[11px] text-zinc-400">
                <span>
                  Tối đa/job:{" "}
                  <strong className="text-zinc-200">
                    {formatLimitLabel(ent.auto_reels_max_urls_per_job, "link")}
                  </strong>
                </span>
                <span>
                  Preset/Reels:{" "}
                  <strong className="text-zinc-200">
                    {formatLimitLabel(ent.auto_reels_max_presets_per_job, "preset")}
                  </strong>
                </span>
              </div>
            </div>

            <div className="rounded-xl border border-zinc-800/80 bg-zinc-950/60 p-3.5 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="flex items-center gap-1.5 font-medium text-zinc-200">
                  <BookOpen className="h-3.5 w-3.5 text-violet-400" />
                  Đăng Truyện hôm nay
                </span>
                <span className="font-mono font-semibold text-white">
                  {storiesUsed} / {storiesLimit < 0 ? "∞" : storiesLimit} truyện
                </span>
              </div>
              {storiesLimit >= 0 ? (
                <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className={`h-full rounded-full transition-all ${
                      storiesPct >= 95
                        ? "bg-rose-500"
                        : storiesPct >= 70
                          ? "bg-amber-500"
                          : "bg-violet-500"
                    }`}
                    style={{ width: `${storiesPct}%` }}
                  />
                </div>
              ) : (
                <div className="text-[11px] text-fuchsia-300">Không giới hạn số truyện cào mỗi ngày</div>
              )}
              <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px]">
                <span
                  className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 ${
                    ent.allow_enhance_hd_fast
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-zinc-800 text-zinc-500"
                  }`}
                >
                  HD Nhanh FFmpeg: {ent.allow_enhance_hd_fast ? "Có" : "Không"}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 ${
                    ent.allow_ai_subtitles
                      ? "bg-sky-500/15 text-sky-300"
                      : "bg-zinc-800 text-zinc-500"
                  }`}
                >
                  AI Phụ đề Whisper: {ent.allow_ai_subtitles ? "Có" : "Khóa"}
                </span>
                <span className="inline-flex items-center gap-1 rounded bg-zinc-800/80 px-1.5 py-0.5 text-zinc-300">
                  <Cpu className="h-3 w-3 text-indigo-400" />
                  {ent.max_concurrency} luồng
                </span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Warnings / Feedback */}
      {statusData && !statusData.sheet_configured && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <strong>Chưa gắn URL Google Apps Script bản quyền:</strong> Vui lòng triển khai file{" "}
            <code className="rounded bg-zinc-900 px-1.5 py-0.5 text-amber-300">
              scripts/google_sheets_licenses.gs
            </code>{" "}
            lên Google Sheet và điền URL vào <code className="rounded bg-zinc-900 px-1.5 py-0.5">LICENSE_SHEET_URL</code>{" "}
            để kích hoạt gửi yêu cầu trực tuyến.
          </div>
        </div>
      )}

      {statusData?.clock_tampered && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5 text-xs text-rose-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <div>
            {statusData.message ||
              "Phát hiện đồng hồ máy tính bị chỉnh lùi so với thời gian máy chủ. Vui lòng đồng bộ lại giờ chuẩn của Windows."}
          </div>
        </div>
      )}

      {loadError && (
        <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-xs text-rose-200">
          Không thể kết nối Backend cục bộ để kiểm tra bản quyền: {loadError}
        </div>
      )}

      {feedback && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${
            feedback.tone === "ok"
              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/35 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="opacity-70 hover:opacity-100"
          >
            Đóng
          </button>
        </div>
      )}

      {/* Machine Identity Card */}
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
              Mã định danh máy tính (Machine ID)
            </div>
            <div className="flex items-center gap-2.5">
              <KeyRound className="h-4 w-4 text-indigo-400" />
              <span className="font-mono text-lg font-bold tracking-wider text-white">
                {statusData?.machine_id || "Đang đọc mã máy..."}
              </span>
            </div>
            <div className="text-xs text-zinc-400">
              Thiết bị: <span className="text-zinc-200">{statusData?.device_name || "—"}</span> · Phiên bản:{" "}
              <span className="text-zinc-200">
                {(statusData?.app_edition || "lite").toUpperCase()} v{statusData?.app_version || "1.0.0-lite"}
              </span>{" "}
              · Xác thực gần nhất:{" "}
              <span className="text-zinc-200">{formatDateTime(statusData?.last_verified_at)}</span>
            </div>
          </div>

          <button
            type="button"
            onClick={() => void handleCopyMachineId()}
            disabled={!statusData?.machine_id}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3.5 py-2 text-xs font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:opacity-40"
          >
            {copiedId ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
            {copiedId ? "Đã sao chép mã máy" : "Sao chép mã máy"}
          </button>
        </div>
      </div>

      {/* 4-Column Pricing Section + Request Form */}
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5 sm:p-6 space-y-6">
        <div className="text-center space-y-3">
          <div>
            <h2 className="text-lg font-semibold text-white">
              {isActive ? "Nâng cấp hoặc gia hạn gói bản quyền" : "Chọn gói bản quyền phù hợp"}
            </h2>
            <p className="mt-1 text-xs text-zinc-400">
              {isActive
                ? "Đăng ký chu kỳ 3 tháng hoặc 6 tháng để được giảm sâu tới 40% so với mua lẻ từng tháng."
                : "Chọn chu kỳ thanh toán 3 tháng hoặc 6 tháng để tiết kiệm hơn, sau đó điền liên hệ bên dưới để Admin kích hoạt."}
            </p>
          </div>

          {/* Centered Cycle Toggle Pill */}
          <div className="flex justify-center">
            <div className="inline-flex items-center gap-1 rounded-2xl border border-zinc-700/80 bg-zinc-950 p-1.5 shadow-inner">
              <button
                type="button"
                onClick={() => handleCycleChange("30d")}
                className={`rounded-xl px-4 py-2 text-xs font-semibold transition ${
                  billingCycle === "30d"
                    ? "bg-violet-600 text-white shadow-md shadow-violet-950/50"
                    : "text-zinc-300 hover:bg-zinc-900 hover:text-white"
                }`}
              >
                Theo tháng
              </button>

              <button
                type="button"
                onClick={() => handleCycleChange("90d")}
                className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                  billingCycle === "90d"
                    ? "bg-violet-600 text-white shadow-md shadow-violet-950/50"
                    : "text-zinc-300 hover:bg-zinc-900 hover:text-white"
                }`}
              >
                <span>3 tháng</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                    billingCycle === "90d"
                      ? "bg-emerald-400/20 text-emerald-200"
                      : "bg-emerald-500/15 text-emerald-400"
                  }`}
                >
                  -{maxDiscountByCycle["90d"]}%
                </span>
              </button>

              <button
                type="button"
                onClick={() => handleCycleChange("180d")}
                className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                  billingCycle === "180d"
                    ? "bg-violet-600 text-white shadow-md shadow-violet-950/50"
                    : "text-zinc-300 hover:bg-zinc-900 hover:text-white"
                }`}
              >
                <span>6 tháng</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                    billingCycle === "180d"
                      ? "bg-emerald-400/20 text-emerald-200"
                      : "bg-emerald-500/15 text-emerald-400"
                  }`}
                >
                  -{maxDiscountByCycle["180d"]}%
                </span>
              </button>
            </div>
          </div>
        </div>

        {/* 4-Column Comparison Cards */}
        <div className="grid gap-4 pt-3 md:grid-cols-2 xl:grid-cols-4 items-stretch">
          {TIER_ORDER.map((tier) => {
            const cardPlan = findPlanForTierAndCycle(plans, tier, billingCycle);
            const base30Plan = findPlanForTierAndCycle(plans, tier, "30d");
            const entForTier = cardPlan?.entitlements ?? FALLBACK_ENTITLEMENTS[tier];
            const pricing = computePricingBreakdown(cardPlan, base30Plan, billingCycle, tier);
            const features = buildTierFeatures(tier, entForTier);
            const isStudioPopular = tier === "studio";
            const isSelected = Boolean(cardPlan && cardPlan.plan_code === selectedPlanCode);
            const capacityText =
              entForTier.auto_reels_daily_limit < 0
                ? "Không giới hạn link Auto Reels/ngày"
                : `Tối đa ${entForTier.auto_reels_daily_limit} link Auto Reels/ngày`;

            return (
              <div
                key={tier}
                role="button"
                tabIndex={0}
                onClick={() => {
                  if (cardPlan) setSelectedPlanCode(cardPlan.plan_code);
                }}
                onKeyDown={(e) => {
                  if ((e.key === "Enter" || e.key === " ") && cardPlan) {
                    e.preventDefault();
                    setSelectedPlanCode(cardPlan.plan_code);
                  }
                }}
                className={`relative flex cursor-pointer flex-col justify-between rounded-2xl p-5 text-left transition ${
                  isStudioPopular
                    ? `border-2 ${
                        isSelected
                          ? "border-amber-300 ring-2 ring-amber-400/40"
                          : "border-amber-400/75 hover:border-amber-300"
                      } bg-gradient-to-b from-amber-500/12 via-zinc-900/95 to-zinc-950 shadow-lg shadow-amber-950/30`
                    : isSelected
                      ? "border-2 border-violet-500 bg-violet-500/10 ring-2 ring-violet-500/35"
                      : "border border-zinc-800 bg-zinc-950/75 hover:border-zinc-700"
                }`}
              >
                {isStudioPopular && (
                  <div className="absolute -top-3.5 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-full border border-amber-200/70 bg-gradient-to-r from-amber-300 via-amber-400 to-yellow-300 px-3.5 py-0.5 text-[11px] font-bold text-amber-950 shadow-md">
                    Được chọn nhiều nhất
                  </div>
                )}

                <div className="space-y-3.5">
                  {/* Tier Heading & Subtitle */}
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <h3
                        className={`text-lg font-extrabold tracking-wide uppercase ${
                          isStudioPopular ? "text-amber-300" : "text-violet-300"
                        }`}
                      >
                        {tier}
                      </h3>
                      {isSelected && (
                        <CheckCircle2
                          className={`h-5 w-5 shrink-0 ${
                            isStudioPopular ? "text-amber-300" : "text-violet-400"
                          }`}
                        />
                      )}
                    </div>
                    <p className="mt-0.5 min-h-[32px] text-xs leading-snug text-zinc-400">
                      {TIER_CARD_TAGLINE[tier]}
                    </p>
                  </div>

                  {/* Price & Savings Block */}
                  <div className="space-y-2">
                    {tier === "trial" ? (
                      <>
                        <div className="text-2xl font-extrabold text-white">Miễn phí</div>
                        <div className="text-xs text-zinc-400">
                          Thời hạn dùng thử {cardPlan?.duration_days ?? 1} ngày (24h)
                        </div>
                      </>
                    ) : (
                      <>
                        <div className="flex items-baseline gap-1">
                          <span className="text-2xl font-extrabold tracking-tight text-white">
                            {pricing.monthlyLabel}
                          </span>
                          <span className="text-xs font-medium text-zinc-400">/th</span>
                        </div>

                        {billingCycle !== "30d" && (
                          <div className="flex flex-wrap items-center gap-1.5 text-xs">
                            {pricing.originalTotalLabel && (
                              <span className="text-zinc-500 line-through">
                                {pricing.originalTotalLabel}
                              </span>
                            )}
                            <span className="font-semibold text-zinc-200">
                              Tổng {pricing.totalLabel}
                            </span>
                            <span className="text-[11px] text-zinc-500">
                              ({cardPlan?.duration_days ?? CYCLE_DAYS[billingCycle]}d)
                            </span>
                          </div>
                        )}

                        {billingCycle !== "30d" && pricing.savedLabel && (
                          <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/12 px-3 py-2 text-center">
                            <div className="text-xs font-bold text-emerald-300">
                              Tiết kiệm {pricing.savedLabel}
                            </div>
                            <div className="text-[10px] text-emerald-400/80">
                              so với mua lẻ từng tháng
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>

                  {/* Capacity Headline */}
                  <div
                    className={`border-t pt-3 text-xs font-bold ${
                      isStudioPopular
                        ? "border-amber-500/25 text-amber-200"
                        : "border-zinc-800/80 text-white"
                    }`}
                  >
                    {capacityText}
                  </div>

                  {/* Feature Comparison Checklist */}
                  <ul className="space-y-2.5 text-[11px] leading-relaxed">
                    {features.map((feat) => (
                      <li key={feat.label} className="flex items-start gap-2">
                        {!feat.unlocked ? (
                          <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-600" />
                        ) : feat.highlight ? (
                          <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                        ) : (
                          <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        )}
                        <span
                          className={
                            !feat.unlocked
                              ? "text-zinc-500 line-through"
                              : feat.highlight
                                ? "font-semibold text-amber-300"
                                : "text-zinc-200"
                          }
                        >
                          {feat.label}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>

                {/* Bottom Card Button */}
                <div className="mt-5 pt-3 border-t border-zinc-800/60">
                  <div
                    className={`w-full rounded-xl py-2 text-center text-xs font-semibold transition ${
                      isSelected
                        ? isStudioPopular
                          ? "bg-amber-400 text-amber-950"
                          : "bg-violet-600 text-white"
                        : isStudioPopular
                          ? "bg-amber-500/15 text-amber-300 hover:bg-amber-500/25"
                          : "bg-zinc-900 text-zinc-300 hover:bg-zinc-800"
                    }`}
                  >
                    {isSelected ? "Đang chọn gói này ✓" : `Chọn gói ${tier.toUpperCase()}`}
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Request Form */}
        <form onSubmit={handleSubmit} className="space-y-4 border-t border-zinc-800/80 pt-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">
                Tên người dùng <span className="text-rose-400">*</span>
              </label>
              <input
                type="text"
                required
                value={userName}
                onChange={(e) => setUserName(e.target.value)}
                placeholder="VD: Nguyễn Văn A"
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">
                Zalo / Số điện thoại liên hệ <span className="text-rose-400">*</span>
              </label>
              <input
                type="text"
                required
                value={contact}
                onChange={(e) => setContact(e.target.value)}
                placeholder="VD: 0909xxxxxx hoặc Zalo..."
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-zinc-300">
              Ghi chú gửi Admin (tùy chọn)
            </label>
            <textarea
              rows={2}
              value={userNote}
              onChange={(e) => setUserNote(e.target.value)}
              placeholder="VD: Đã chuyển khoản gói 6 tháng, cần duyệt sớm hoặc nâng cấp gói..."
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-xs text-zinc-400">
              Gói đã chọn:{" "}
              <strong className="text-white">
                {selectedPlan
                  ? `${selectedPlan.name} (${selectedPlan.duration_days} ngày${selectedPlan.price_label ? ` · ${selectedPlan.price_label}` : ""})`
                  : "Studio · 6 Tháng"}
              </strong>
            </div>

            <button
              type="submit"
              disabled={requestMutation.isPending || !statusData?.sheet_configured}
              className="inline-flex items-center gap-2 rounded-lg bg-violet-600 px-5 py-2.5 text-xs font-semibold text-white transition hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {requestMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              {isActive
                ? "Gửi yêu cầu gia hạn / nâng cấp"
                : isPending
                  ? "Cập nhật & gửi lại yêu cầu"
                  : "Gửi yêu cầu kích hoạt bản quyền"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
