import { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  ExternalLink,
  Film,
  Loader2,
  Save,
  Sparkles,
  X,
} from "lucide-react";
import { fetchUserUsageDetail, updateLicenseAdmin } from "../api/adminApi";
import {
  TIER_LIST,
  TIER_META,
  inferTier,
  type AdminCredentials,
  type AdminLicenseRecord,
  type AdminPlanItem,
  type AdminUserUsageDetailResponse,
  type LicenseTier,
} from "../types";

interface UserUsageDetailModalProps {
  creds: AdminCredentials;
  rec: AdminLicenseRecord;
  plans: AdminPlanItem[];
  onClose: () => void;
  onUpdated: () => Promise<void>;
  onBanner: (tone: "ok" | "error", text: string) => void;
}

function fmtDate(iso: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtLimit(val: number): string {
  return val < 0 ? "∞" : String(val);
}

export function UserUsageDetailModal({
  creds,
  rec,
  plans,
  onClose,
  onUpdated,
  onBanner,
}: UserUsageDetailModalProps) {
  const [detail, setDetail] = useState<AdminUserUsageDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const initTier = rec.effective_tier || inferTier(rec.tier, rec.plan_code);
  const initFullModeOverride = ((): "default" | "full" | "lite" => {
    if (rec.custom_entitlements_json) {
      try {
        const parsed = JSON.parse(rec.custom_entitlements_json);
        if (parsed && typeof parsed === "object" && "allow_full_features" in parsed) {
          return parsed.allow_full_features ? "full" : "lite";
        }
      } catch {
        // ignore invalid json
      }
    }
    return "default";
  })();
  const [editTier, setEditTier] = useState<LicenseTier>(initTier);
  const [editPlanCode, setEditPlanCode] = useState<string>(rec.plan_code || `${initTier}_30d`);
  const [editFullMode, setEditFullMode] = useState<"default" | "full" | "lite">(initFullModeOverride);
  const [editCustomJson, setEditCustomJson] = useState<string>(rec.custom_entitlements_json || "");
  const [editAdminNote, setEditAdminNote] = useState<string>(rec.admin_note || "");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    void fetchUserUsageDetail(creds, rec.machine_id, 30)
      .then((res) => {
        if (active) setDetail(res);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Không tải được thống kê lưu lượng.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [creds, rec.machine_id]);

  const handleSaveOverrides = async (e: React.FormEvent) => {
    e.preventDefault();
    if (editCustomJson.trim()) {
      try {
        JSON.parse(editCustomJson.trim());
      } catch {
        onBanner("error", "JSON ghi đè VIP không hợp lệ.");
        return;
      }
    }
    setSaving(true);
    try {
      await updateLicenseAdmin(creds, {
        machine_id: rec.machine_id,
        plan_code: editPlanCode,
        tier: editTier,
        custom_entitlements_json: editCustomJson.trim(),
        full_mode_override: editTier === "studio" ? editFullMode : "default",
        admin_note: editAdminNote.trim(),
      });
      onBanner("ok", `Đã cập nhật hạng gói / hạn mức riêng cho ${rec.machine_id}.`);
      await onUpdated();
      onClose();
    } catch (err) {
      onBanner("error", err instanceof Error ? err.message : "Lưu thay đổi thất bại.");
    } finally {
      setSaving(false);
    }
  };

  const summary = detail?.summary || rec.usage_summary;
  const effEnt = rec.effective_entitlements;
  const tierMeta = TIER_META[initTier] || TIER_META.basic;

  const avgReelsPerActiveDay =
    summary && summary.active_days_30d > 0
      ? Math.round((summary.last_30d.auto_reels_links / summary.active_days_30d) * 10) / 10
      : 0;
  const avgUtilization =
    effEnt && effEnt.auto_reels_daily_limit > 0 && avgReelsPerActiveDay > 0
      ? Math.min(100, Math.round((avgReelsPerActiveDay / effEnt.auto_reels_daily_limit) * 100))
      : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-zinc-800 bg-zinc-900/70 px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold text-white">
                Chi tiết &amp; Lưu lượng — {rec.user_name || "Khách hàng"}
              </h3>
              <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${tierMeta.badgeCls}`}>
                Hạng {tierMeta.label}
              </span>
            </div>
            <div className="mt-1 flex flex-wrap gap-3 text-xs text-zinc-400">
              <span className="font-mono text-indigo-300">{rec.machine_id}</span>
              <span>· {rec.contact || "Không có SĐT"}</span>
              <span>· Thiết bị: {rec.device_name || "—"}</span>
              <span>· Gói: {rec.plan_name || rec.plan_code || "—"}</span>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
          {/* Usage Windows KPIs */}
          {summary && (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { label: "Hôm nay", win: summary.today, accent: "border-emerald-500/30" },
                { label: "7 ngày qua", win: summary.last_7d, accent: "border-sky-500/30" },
                { label: "30 ngày qua", win: summary.last_30d, accent: "border-indigo-500/30" },
                { label: "Toàn thời gian", win: summary.all_time, accent: "border-fuchsia-500/30" },
              ].map((card) => (
                <div
                  key={card.label}
                  className={`rounded-xl border bg-zinc-900/60 p-3.5 space-y-1.5 ${card.accent}`}
                >
                  <div className="flex items-center justify-between text-[11px] font-semibold text-zinc-400">
                    <span>{card.label}</span>
                    <Activity className="h-3.5 w-3.5 text-zinc-500" />
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-300">Auto Reels:</span>
                    <strong className="font-mono text-white">
                      {card.win.auto_reels_links} link ({card.win.auto_reels_jobs} job)
                    </strong>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-300">Đăng Truyện:</span>
                    <strong className="font-mono text-violet-300">{card.win.stories_scraped}</strong>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-300">Video render:</span>
                    <strong className="font-mono text-amber-300">{card.win.videos_rendered}</strong>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Plan utilization & active limits */}
          {effEnt && summary && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/40 px-4 py-3">
              <div className="flex flex-wrap items-center gap-4 text-[11px] text-zinc-300">
                <span>
                  <Sparkles className="mr-1 inline h-3.5 w-3.5 text-amber-400" />
                  Định mức Auto/ngày: <strong className="text-white">{fmtLimit(effEnt.auto_reels_daily_limit)}</strong>
                </span>
                <span>
                  <BookOpen className="mr-1 inline h-3.5 w-3.5 text-violet-400" />
                  Định mức Truyện/ngày: <strong className="text-white">{fmtLimit(effEnt.stories_daily_limit)}</strong>
                </span>
                <span>
                  Luồng tối đa: <strong className="text-white">{effEnt.max_concurrency}</strong>
                </span>
                <span>
                  Ngày hoạt động (30d): <strong className="text-emerald-300">{summary.active_days_30d} ngày</strong>
                </span>
                {avgUtilization !== null && (
                  <span>
                    Mức khai thác TB:{" "}
                    <strong
                      className={
                        avgUtilization >= 80
                          ? "text-rose-300"
                          : avgUtilization >= 50
                            ? "text-amber-300"
                            : "text-emerald-300"
                      }
                    >
                      {avgUtilization}%/ngày ({avgReelsPerActiveDay} link)
                    </strong>
                  </span>
                )}
              </div>
              <div className="text-[11px] text-zinc-500">
                Ghi nhận cuối: {fmtDate(summary.last_active_at || rec.last_seen_at)}
              </div>
            </div>
          )}

          {/* Daily history & Recent links */}
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-zinc-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              Đang tải lịch sử lưu lượng từ Google Sheets...
            </div>
          ) : error ? (
            <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-rose-200">
              {error}
            </div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {/* Day-by-day history */}
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-3.5">
                <div className="mb-2.5 flex items-center gap-1.5 font-semibold text-white">
                  <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
                  Lưu lượng 30 ngày gần nhất ({detail?.daily_history.length ?? 0} ngày có hoạt động)
                </div>
                {!detail || detail.daily_history.length === 0 ? (
                  <div className="py-6 text-center text-zinc-500">
                    Chưa có dữ liệu lưu lượng chi tiết theo ngày.
                  </div>
                ) : (
                  <div className="max-h-60 overflow-y-auto">
                    <table className="w-full text-left text-[11px]">
                      <thead className="sticky top-0 bg-zinc-900 text-zinc-400">
                        <tr>
                          <th className="py-1.5 pr-2">Ngày (VN)</th>
                          <th className="py-1.5 pr-2 text-right">Link Reels</th>
                          <th className="py-1.5 pr-2 text-right">Jobs</th>
                          <th className="py-1.5 pr-2 text-right">Truyện</th>
                          <th className="py-1.5 text-right">Video</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-800/60">
                        {detail.daily_history.map((d) => (
                          <tr key={d.date_vn} className="hover:bg-zinc-900/60">
                            <td className="py-1.5 pr-2 font-mono text-zinc-200">{d.date_vn}</td>
                            <td className="py-1.5 pr-2 text-right font-semibold text-amber-300">
                              {d.auto_reels_links}
                            </td>
                            <td className="py-1.5 pr-2 text-right text-zinc-300">
                              {d.auto_reels_jobs}
                            </td>
                            <td className="py-1.5 pr-2 text-right text-violet-300">
                              {d.stories_scraped}
                            </td>
                            <td className="py-1.5 text-right text-emerald-300">
                              {d.videos_rendered}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Recent AutoReels Links */}
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-3.5">
                <div className="mb-2.5 flex items-center gap-1.5 font-semibold text-white">
                  <Film className="h-3.5 w-3.5 text-emerald-400" />
                  Link AutoReels chạy gần đây ({detail?.recent_autoreels.length ?? 0})
                </div>
                {!detail || detail.recent_autoreels.length === 0 ? (
                  <div className="py-6 text-center text-zinc-500">
                    Chưa có lịch sử link AutoReels từ máy này.
                  </div>
                ) : (
                  <div className="max-h-60 space-y-2 overflow-y-auto pr-1">
                    {detail.recent_autoreels.map((item) => (
                      <div
                        key={item.row_id}
                        className="flex items-start justify-between gap-2 rounded-lg border border-zinc-800/80 bg-zinc-950/60 p-2 text-[11px]"
                      >
                        <div className="min-w-0 flex-1">
                          <a
                            href={item.reels_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex max-w-full items-center gap-1 truncate font-mono text-indigo-300 hover:underline"
                          >
                            <span className="truncate">{item.reels_url}</span>
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                          <div className="mt-0.5 text-[10px] text-zinc-500">
                            {item.timestamp_vn} · Job: {item.job_id || "—"}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Admin Quick Tier / VIP Custom Entitlements Override */}
          <form
            onSubmit={(e) => void handleSaveOverrides(e)}
            className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4 space-y-3"
          >
            <div className="font-semibold text-white">
              Chuyển hạng gói &amp; Ghi đè hạn mức riêng (VIP override)
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-zinc-400">Hạng gói</label>
                <select
                  value={editTier}
                  onChange={(e) => setEditTier(e.target.value as LicenseTier)}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                >
                  {TIER_LIST.map((t) => (
                    <option key={t} value={t}>
                      {TIER_META[t].label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-zinc-400">Mã gói đang áp dụng</label>
                <select
                  value={editPlanCode}
                  onChange={(e) => {
                    const code = e.target.value;
                    setEditPlanCode(code);
                    const matched = plans.find((p) => p.plan_code === code);
                    if (matched) setEditTier(inferTier(matched.tier, matched.plan_code));
                  }}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                >
                  {plans
                    .filter((p) => p.plan_code !== "plan_30d")
                    .map((p) => (
                      <option key={p.plan_code} value={p.plan_code}>
                        {p.name} ({p.duration_days}d)
                      </option>
                    ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-zinc-400">Ghi chú Admin</label>
                <input
                  type="text"
                  value={editAdminNote}
                  onChange={(e) => setEditAdminNote(e.target.value)}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-zinc-400">
                Chế độ giao diện trên máy này (Lite ⇄ Full)
              </label>
              <select
                disabled={editTier !== "studio"}
                value={editTier === "studio" ? editFullMode : "lite"}
                onChange={(e) => setEditFullMode(e.target.value as "default" | "full" | "lite")}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-fuchsia-500 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {editTier === "studio" ? (
                  <>
                    <option value="default">Theo mặc định của hạng Studio (mở Bản Full)</option>
                    <option value="full">Bật Bản Full (8 tab — Analytics, Token, Auto Post, Proxy...)</option>
                    <option value="lite">Khóa về Bản Lite (chỉ 3 tab Content, Media Studio, Bản quyền)</option>
                  </>
                ) : (
                  <option value="lite">Chỉ bản Lite — cần chuyển hạng gói sang Studio để bật Bản Full</option>
                )}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-zinc-400">
                JSON ghi đè hạn mức riêng cho máy này (để trống = dùng chuẩn của gói)
              </label>
              <input
                type="text"
                value={editCustomJson}
                onChange={(e) => setEditCustomJson(e.target.value)}
                placeholder='VD: {"max_concurrency": 6, "auto_reels_daily_limit": 200}'
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-white outline-none focus:border-indigo-500"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                Lưu thay đổi gói / VIP
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
