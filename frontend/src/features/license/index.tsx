import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clapperboard,
  Clock,
  Copy,
  Film,
  KeyRound,
  Loader2,
  Lock,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  WifiOff,
} from "lucide-react";
import { fetchLicensePlans, submitLicenseRequest } from "./api";
import type { LicenseStatus } from "./types";

interface LicenseModuleProps {
  statusData: LicenseStatus | null;
  isRefreshing: boolean;
  loadError: string | null;
  onRefresh: () => Promise<LicenseStatus | undefined>;
  onStatusUpdated: (next: LicenseStatus) => void;
  onOpenContentTab?: () => void;
  onOpenMediaTab?: () => void;
}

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

export function LicenseModule({
  statusData,
  isRefreshing,
  loadError,
  onRefresh,
  onStatusUpdated,
  onOpenContentTab,
  onOpenMediaTab,
}: LicenseModuleProps) {
  const [selectedPlanCode, setSelectedPlanCode] = useState<string>("plan_30d");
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
      setSelectedPlanCode(plans[0].plan_code);
    }
  }, [plans, selectedPlanCode]);

  useEffect(() => {
    if (!statusData) return;
    if (!userName && statusData.user_name) setUserName(statusData.user_name);
    if (!contact && statusData.contact) setContact(statusData.contact);
    if (!userNote && statusData.user_note) setUserNote(statusData.user_note);
  }, [statusData, userName, contact, userNote]);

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

  const selectedPlan = plans.find((p) => p.plan_code === selectedPlanCode) ?? plans[0] ?? null;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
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
                Bản quyền ứng dụng
              </h1>
              <p className="text-xs text-zinc-400">
                {isUnlocked
                  ? "Thiết bị này đã được kích hoạt bản quyền hợp lệ."
                  : "Ứng dụng đang ở chế độ khóa. Vui lòng chọn gói và gửi yêu cầu để Admin cấp bản quyền."}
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
                  Đang có yêu cầu gia hạn thêm <strong>{statusData?.pending_renewal_days} ngày</strong> (gửi lúc{" "}
                  {formatDateTime(statusData?.pending_renewal_at)}) — đang chờ Admin duyệt cộng dồn.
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

      {/* Plan Selection + Request Form */}
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5 space-y-5">
        <div>
          <h2 className="text-base font-semibold text-white">
            {isActive ? "Gia hạn thêm thời gian sử dụng" : "Chọn gói kích hoạt bản quyền"}
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            {isActive
              ? "Thời gian gia hạn sau khi Admin duyệt sẽ được cộng dồn trực tiếp vào ngày hết hạn hiện tại."
              : "Chọn gói bản quyền phù hợp, điền thông tin liên hệ và nhấn gửi yêu cầu để Admin kích hoạt cho máy này."}
          </p>
        </div>

        {/* Plans Grid */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {plans.map((plan) => {
            const selected = plan.plan_code === selectedPlanCode;
            return (
              <button
                key={plan.plan_code}
                type="button"
                onClick={() => setSelectedPlanCode(plan.plan_code)}
                className={`flex flex-col justify-between rounded-xl border p-4 text-left transition ${
                  selected
                    ? "border-indigo-500 bg-indigo-500/10 ring-1 ring-indigo-500/40"
                    : "border-zinc-800 bg-zinc-950/60 hover:border-zinc-700"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-white">{plan.name}</span>
                    {selected && <CheckCircle2 className="h-4 w-4 text-indigo-400" />}
                  </div>
                  <div className="mt-1 text-xl font-bold text-indigo-300">
                    {plan.duration_days} ngày
                  </div>
                  {plan.description && (
                    <p className="mt-1.5 text-[11px] leading-relaxed text-zinc-400">
                      {plan.description}
                    </p>
                  )}
                </div>
                {plan.price_label && (
                  <div className="mt-3 border-t border-zinc-800/80 pt-2 text-xs font-medium text-zinc-300">
                    {plan.price_label}
                  </div>
                )}
              </button>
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
              placeholder="VD: Đã chuyển khoản, cần duyệt sớm giúp mình..."
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-xs text-zinc-400">
              Gói đã chọn:{" "}
              <strong className="text-zinc-200">
                {selectedPlan ? `${selectedPlan.name} (${selectedPlan.duration_days} ngày)` : "Gói 30 ngày"}
              </strong>
            </div>

            <button
              type="submit"
              disabled={requestMutation.isPending || !statusData?.sheet_configured}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {requestMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              {isActive
                ? "Gửi yêu cầu gia hạn bản quyền"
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
