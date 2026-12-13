import { useEffect, useMemo, useState } from "react";
import { Check, Loader2, Plus, Save, Sliders } from "lucide-react";
import { savePlan, saveTierEntitlements } from "../api/adminApi";
import {
  TIER_DEFAULT_ENTITLEMENTS,
  TIER_LIST,
  TIER_META,
  inferTier,
  type AdminCredentials,
  type AdminPlanItem,
  type LicenseTier,
  type PlanEntitlements,
} from "../types";

interface PlansManagerProps {
  creds: AdminCredentials;
  plans: AdminPlanItem[];
  onRefresh: () => Promise<void>;
  onBanner: (tone: "ok" | "error", text: string) => void;
}

function UnlimitedNumberField({
  label,
  value,
  min = 1,
  onChange,
}: {
  label: string;
  value: number;
  min?: number;
  onChange: (next: number) => void;
}) {
  const isUnlimited = value < 0;
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <label className="text-xs font-medium text-zinc-200">{label}</label>
        <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-fuchsia-300">
          <input
            type="checkbox"
            checked={isUnlimited}
            onChange={(e) => onChange(e.target.checked ? -1 : Math.max(min, 50))}
            className="h-3.5 w-3.5 accent-fuchsia-500"
          />
          Không giới hạn
        </label>
      </div>
      <input
        type="number"
        min={min}
        disabled={isUnlimited}
        value={isUnlimited ? "" : value}
        placeholder={isUnlimited ? "Không giới hạn (-1)" : ""}
        onChange={(e) => onChange(Math.max(min, Number(e.target.value) || min))}
        className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white outline-none focus:border-indigo-500 disabled:opacity-50"
      />
    </div>
  );
}

export function PlansManager({
  creds,
  plans,
  onRefresh,
  onBanner,
}: PlansManagerProps) {
  const [selectedTier, setSelectedTier] = useState<LicenseTier>("basic");

  const tierPlans = useMemo(
    () =>
      plans.filter(
        (p) => inferTier(p.tier, p.plan_code) === selectedTier && p.plan_code !== "plan_30d",
      ),
    [plans, selectedTier],
  );

  const [tierEnt, setTierEnt] = useState<PlanEntitlements>(
    () => ({ ...TIER_DEFAULT_ENTITLEMENTS.basic }),
  );
  const [savingTier, setSavingTier] = useState(false);

  const [draft, setDraft] = useState<AdminPlanItem>({
    plan_code: "",
    name: "",
    duration_days: 30,
    price_label: "299.000đ",
    description: "",
    is_active: true,
    sort_order: plans.length + 1,
    tier: "basic",
    entitlements: { ...TIER_DEFAULT_ENTITLEMENTS.basic },
  });
  const [savingPlan, setSavingPlan] = useState(false);

  useEffect(() => {
    const firstOfTier = plans.find(
      (p) => inferTier(p.tier, p.plan_code) === selectedTier && p.plan_code !== "plan_30d",
    );
    const nextEnt: PlanEntitlements = {
      ...TIER_DEFAULT_ENTITLEMENTS[selectedTier],
      ...(firstOfTier?.entitlements || {}),
      allow_full_features:
        selectedTier === "studio"
          ? Boolean(firstOfTier?.entitlements?.allow_full_features ?? true)
          : false,
    };
    setTierEnt(nextEnt);
    if (firstOfTier) {
      setDraft({ ...firstOfTier, tier: selectedTier, entitlements: nextEnt });
    } else {
      setDraft({
        plan_code: `${selectedTier}_30d`,
        name: `${TIER_META[selectedTier].label} · 1 Tháng`,
        duration_days: selectedTier === "trial" ? 1 : 30,
        price_label: selectedTier === "trial" ? "Miễn phí" : "Liên hệ Admin",
        description: "",
        is_active: true,
        sort_order: plans.length + 1,
        tier: selectedTier,
        entitlements: nextEnt,
      });
    }
  }, [selectedTier, plans]);

  const handleSaveTierEntitlements = async () => {
    setSavingTier(true);
    try {
      const normalizedEnt: PlanEntitlements = {
        ...tierEnt,
        allow_full_features: selectedTier === "studio" ? Boolean(tierEnt.allow_full_features) : false,
      };
      await saveTierEntitlements(creds, selectedTier, normalizedEnt);
      onBanner(
        "ok",
        `Đã lưu hạn mức chung cho toàn bộ các gói thuộc hạng ${TIER_META[selectedTier].label}.`,
      );
      await onRefresh();
    } catch (err) {
      onBanner("error", err instanceof Error ? err.message : "Lưu hạn mức thất bại.");
    } finally {
      setSavingTier(false);
    }
  };

  const handleSavePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft.plan_code.trim() || !draft.name.trim()) {
      onBanner("error", "Vui lòng nhập mã gói (plan_code) và tên gói.");
      return;
    }
    setSavingPlan(true);
    try {
      await savePlan(creds, {
        ...draft,
        plan_code: draft.plan_code.trim(),
        name: draft.name.trim(),
        tier: selectedTier,
        entitlements: tierEnt,
      });
      onBanner("ok", `Đã lưu gói ${draft.name} thuộc hạng ${TIER_META[selectedTier].label}.`);
      await onRefresh();
    } catch (err) {
      onBanner("error", err instanceof Error ? err.message : "Lưu gói thất bại.");
    } finally {
      setSavingPlan(false);
    }
  };

  const meta = TIER_META[selectedTier];

  return (
    <div className="space-y-6">
      {/* Tier Segmented Tabs */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {TIER_LIST.map((tier) => {
          const m = TIER_META[tier];
          const count = plans.filter(
            (p) => inferTier(p.tier, p.plan_code) === tier && p.plan_code !== "plan_30d",
          ).length;
          const activeCount = plans.filter(
            (p) =>
              inferTier(p.tier, p.plan_code) === tier &&
              p.plan_code !== "plan_30d" &&
              p.is_active,
          ).length;
          const selected = selectedTier === tier;
          return (
            <button
              key={tier}
              type="button"
              onClick={() => setSelectedTier(tier)}
              className={`rounded-xl border p-4 text-left transition ${
                selected
                  ? `${m.tabActiveCls} ring-1 ring-white/20`
                  : "border-zinc-800 bg-zinc-900/50 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-bold text-white">Hạng {m.label}</span>
                <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${m.badgeCls}`}>
                  {activeCount}/{count} gói mở
                </span>
              </div>
              <div className="mt-1 text-[11px] opacity-80">{m.subtitle}</div>
            </button>
          );
        })}
      </div>

      {/* Tier Entitlements Configuration */}
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Sliders className="h-4 w-4 text-indigo-400" />
            <div>
              <h2 className="text-sm font-semibold text-white">
                Cấu hình 7 hạn mức &amp; quyền lợi — Hạng {meta.label}
              </h2>
              <p className="text-[11px] text-zinc-400">
                Áp dụng đồng bộ cho tất cả chu kỳ (1 ngày / 30 ngày / 90 ngày) nằm trong hạng {meta.label}.
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={savingTier}
            onClick={() => void handleSaveTierEntitlements()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {savingTier ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
            Lưu hạn mức hạng {meta.label}
          </button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <UnlimitedNumberField
            label="Auto Reels – Tổng số link / ngày"
            value={tierEnt.auto_reels_daily_limit}
            min={1}
            onChange={(val) => setTierEnt({ ...tierEnt, auto_reels_daily_limit: val })}
          />
          <UnlimitedNumberField
            label="Auto Reels – Tối đa link / 1 job"
            value={tierEnt.auto_reels_max_urls_per_job}
            min={1}
            onChange={(val) => setTierEnt({ ...tierEnt, auto_reels_max_urls_per_job: val })}
          />
          <UnlimitedNumberField
            label="Auto Reels – Tối đa Preset / 1 Reels"
            value={tierEnt.auto_reels_max_presets_per_job}
            min={1}
            onChange={(val) => setTierEnt({ ...tierEnt, auto_reels_max_presets_per_job: val })}
          />
          <UnlimitedNumberField
            label="Đăng Truyện – Số truyện cào / ngày"
            value={tierEnt.stories_daily_limit}
            min={1}
            onChange={(val) => setTierEnt({ ...tierEnt, stories_daily_limit: val })}
          />
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 space-y-2">
            <label className="block text-xs font-medium text-zinc-200">
              Số luồng chạy song song tối đa (1–8)
            </label>
            <input
              type="number"
              min={1}
              max={8}
              value={tierEnt.max_concurrency}
              onChange={(e) =>
                setTierEnt({
                  ...tierEnt,
                  max_concurrency: Math.max(1, Math.min(8, Number(e.target.value) || 1)),
                })
              }
              className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white outline-none focus:border-indigo-500"
            />
          </div>
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 space-y-2">
            <label className="block text-xs font-medium text-zinc-200">
              Dự phòng Offline (giờ)
            </label>
            <input
              type="number"
              min={0}
              max={720}
              value={tierEnt.offline_grace_hours}
              onChange={(e) =>
                setTierEnt({
                  ...tierEnt,
                  offline_grace_hours: Math.max(0, Number(e.target.value) || 0),
                })
              }
              className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-white outline-none focus:border-indigo-500"
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-4 pt-1 text-xs">
          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-zinc-200">
            <input
              type="checkbox"
              checked={tierEnt.allow_enhance_hd_fast}
              onChange={(e) =>
                setTierEnt({ ...tierEnt, allow_enhance_hd_fast: e.target.checked })
              }
              className="h-4 w-4 accent-emerald-500"
            />
            Làm nét video HD Nhanh (FFmpeg)
          </label>
          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-zinc-200">
            <input
              type="checkbox"
              checked={tierEnt.allow_ai_subtitles}
              onChange={(e) =>
                setTierEnt({ ...tierEnt, allow_ai_subtitles: e.target.checked })
              }
              className="h-4 w-4 accent-sky-500"
            />
            AI Phụ đề tiếng Anh offline (Whisper)
          </label>
          <label
            className={`flex items-center gap-2 rounded-lg border px-3 py-2 ${
              selectedTier === "studio"
                ? "cursor-pointer border-fuchsia-500/40 bg-fuchsia-500/10 text-fuchsia-100"
                : "cursor-not-allowed border-zinc-800 bg-zinc-950/40 text-zinc-500 opacity-75"
            }`}
          >
            <input
              type="checkbox"
              disabled={selectedTier !== "studio"}
              checked={selectedTier === "studio" ? Boolean(tierEnt.allow_full_features) : false}
              onChange={(e) => {
                if (selectedTier === "studio") {
                  setTierEnt({ ...tierEnt, allow_full_features: e.target.checked });
                }
              }}
              className="h-4 w-4 accent-fuchsia-500"
            />
            <span>
              Mở khóa toàn bộ tính năng Bản Full (Analytics, Token/BM, Auto Post, Proxy, Cài đặt)
            </span>
            {selectedTier !== "studio" && (
              <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-medium text-zinc-400">
                Chỉ mở ở hạng Studio
              </span>
            )}
          </label>
        </div>
      </div>

      {/* Tier Cycle Packages + Edit Form */}
      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <div className="space-y-3">
          <h3 className="text-sm font-semibold text-white">
            Các chu kỳ gói thuộc hạng {meta.label} ({tierPlans.length})
          </h3>
          {tierPlans.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-800 bg-zinc-900/30 p-8 text-center text-xs text-zinc-500">
              Chưa có chu kỳ gói nào trong hạng {meta.label}. Hãy tạo ở biểu mẫu bên phải.
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {tierPlans.map((p) => (
                <div
                  key={p.plan_code}
                  className="flex flex-col justify-between rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-white">{p.name}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          p.is_active
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-zinc-800 text-zinc-400"
                        }`}
                      >
                        {p.is_active ? "Đang mở" : "Đang ẩn"}
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-zinc-500">{p.plan_code}</div>
                    <div className="mt-2 flex items-baseline gap-2">
                      <span className="text-lg font-bold text-indigo-300">
                        {p.price_label || "Liên hệ"}
                      </span>
                      <span className="text-xs text-zinc-400">/ {p.duration_days} ngày</span>
                    </div>
                    {p.description && (
                      <p className="mt-1.5 text-xs text-zinc-400">{p.description}</p>
                    )}
                  </div>
                  <div className="mt-3 flex items-center justify-between border-t border-zinc-800 pt-2.5 text-xs">
                    <span className="text-zinc-500">Thứ tự: #{p.sort_order}</span>
                    <button
                      type="button"
                      onClick={() =>
                        setDraft({ ...p, tier: selectedTier, entitlements: tierEnt })
                      }
                      className="text-indigo-400 hover:text-indigo-300"
                    >
                      Chỉnh sửa chu kỳ
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Thêm / Sửa chu kỳ ({meta.label})
            </h3>
            <button
              type="button"
              onClick={() =>
                setDraft({
                  plan_code: `${selectedTier}_90d`,
                  name: `${meta.label} · 3 Tháng`,
                  duration_days: 90,
                  price_label: "Liên hệ Admin",
                  description: "",
                  is_active: true,
                  sort_order: plans.length + 1,
                  tier: selectedTier,
                  entitlements: tierEnt,
                })
              }
              className="inline-flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
            >
              <Plus className="h-3.5 w-3.5" />
              Tạo mới
            </button>
          </div>

          <form onSubmit={(e) => void handleSavePlan(e)} className="mt-4 space-y-3 text-xs">
            <div>
              <label className="mb-1 block text-zinc-400">Mã gói (plan_code) *</label>
              <input
                type="text"
                required
                value={draft.plan_code}
                onChange={(e) => setDraft({ ...draft, plan_code: e.target.value })}
                placeholder={`VD: ${selectedTier}_30d, ${selectedTier}_90d`}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-white outline-none focus:border-indigo-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-zinc-400">Tên hiển thị *</label>
              <input
                type="text"
                required
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                placeholder={`VD: ${meta.label} · 1 Tháng`}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white outline-none focus:border-indigo-500"
              />
            </div>
              <div className="mb-2 flex flex-wrap gap-1">
                {[
                  { d: 1, label: "1d", suffix: "1d", name: "1 Ngày" },
                  { d: 30, label: "1T (30d)", suffix: "30d", name: "1 Tháng" },
                  { d: 90, label: "3T (90d)", suffix: "90d", name: "3 Tháng" },
                  { d: 180, label: "6T (180d)", suffix: "180d", name: "6 Tháng" },
                ].map((c) => (
                  <button
                    key={c.d}
                    type="button"
                    onClick={() =>
                      setDraft({
                        ...draft,
                        plan_code: `${selectedTier}_${c.suffix}`,
                        name: `${meta.label} · ${c.name}`,
                        duration_days: c.d,
                      })
                    }
                    className={`rounded border px-2 py-0.5 text-[10px] font-medium ${
                      draft.duration_days === c.d
                        ? "border-indigo-500 bg-indigo-500/20 text-indigo-200"
                        : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-zinc-400">Số ngày *</label>
                <input
                  type="number"
                  min={1}
                  required
                  value={draft.duration_days}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      duration_days: Math.max(1, Number(e.target.value) || 1),
                    })
                  }
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="mb-1 block text-zinc-400">Thứ tự</label>
                <input
                  type="number"
                  min={1}
                  value={draft.sort_order}
                  onChange={(e) =>
                    setDraft({ ...draft, sort_order: Number(e.target.value) || 1 })
                  }
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white outline-none focus:border-indigo-500"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-zinc-400">Nhãn giá</label>
              <input
                type="text"
                value={draft.price_label}
                onChange={(e) => setDraft({ ...draft, price_label: e.target.value })}
                placeholder="VD: 299.000đ"
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white outline-none focus:border-indigo-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-zinc-400">Mô tả</label>
              <textarea
                rows={2}
                value={draft.description}
                onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white outline-none focus:border-indigo-500"
              />
            </div>
            <label className="flex cursor-pointer items-center gap-2 text-zinc-300">
              <input
                type="checkbox"
                checked={draft.is_active}
                onChange={(e) => setDraft({ ...draft, is_active: e.target.checked })}
              />
              Hiển thị gói này trên ứng dụng
            </label>

            <button
              type="submit"
              disabled={savingPlan}
              className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {savingPlan ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Save className="h-4 w-4" />
              )}
              Lưu chu kỳ gói
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
