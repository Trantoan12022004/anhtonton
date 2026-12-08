import { useState } from "react";
import { Loader2, Plus, Save } from "lucide-react";
import { savePlan } from "../api/adminApi";
import type { AdminCredentials, AdminPlanItem } from "../types";

interface PlansManagerProps {
  creds: AdminCredentials;
  plans: AdminPlanItem[];
  onRefresh: () => Promise<void>;
  onBanner: (tone: "ok" | "error", text: string) => void;
}

export function PlansManager({
  creds,
  plans,
  onRefresh,
  onBanner,
}: PlansManagerProps) {
  const [draft, setDraft] = useState<AdminPlanItem>({
    plan_code: "",
    name: "",
    duration_days: 30,
    price_label: "Liên hệ Admin",
    description: "",
    is_active: true,
    sort_order: plans.length + 1,
  });
  const [saving, setSaving] = useState(false);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft.plan_code.trim() || !draft.name.trim()) {
      onBanner("error", "Vui lòng nhập mã gói (plan_code) và tên gói.");
      return;
    }
    setSaving(true);
    try {
      await savePlan(creds, {
        ...draft,
        plan_code: draft.plan_code.trim(),
        name: draft.name.trim(),
      });
      onBanner("ok", `Đã lưu gói ${draft.name} (${draft.duration_days} ngày).`);
      await onRefresh();
    } catch (err) {
      onBanner("error", err instanceof Error ? err.message : "Lưu gói thất bại.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
      <div className="space-y-3">
        <h2 className="text-sm font-semibold text-white">
          Danh sách gói kích hoạt ({plans.length})
        </h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {plans.map((p) => (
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
                <div className="mt-2 text-xl font-bold text-indigo-300">
                  {p.duration_days} ngày
                </div>
                {p.description && (
                  <p className="mt-1 text-xs text-zinc-400">{p.description}</p>
                )}
              </div>
              <div className="mt-3 flex items-center justify-between border-t border-zinc-800 pt-2.5 text-xs">
                <span className="text-zinc-300">{p.price_label || "—"}</span>
                <button
                  type="button"
                  onClick={() => setDraft({ ...p })}
                  className="text-indigo-400 hover:text-indigo-300"
                >
                  Chỉnh sửa
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-white">Thêm / Sửa gói cước</h3>
          <button
            type="button"
            onClick={() =>
              setDraft({
                plan_code: "",
                name: "",
                duration_days: 30,
                price_label: "Liên hệ Admin",
                description: "",
                is_active: true,
                sort_order: plans.length + 1,
              })
            }
            className="inline-flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
          >
            <Plus className="h-3.5 w-3.5" />
            Tạo mới
          </button>
        </div>

        <form onSubmit={(e) => void handleSave(e)} className="mt-4 space-y-3 text-xs">
          <div>
            <label className="mb-1 block text-zinc-400">Mã gói (plan_code) *</label>
            <input
              type="text"
              required
              value={draft.plan_code}
              onChange={(e) => setDraft({ ...draft, plan_code: e.target.value })}
              placeholder="VD: plan_30d, plan_90d"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-white outline-none focus:border-indigo-500"
            />
          </div>
          <div>
            <label className="mb-1 block text-zinc-400">Tên gói *</label>
            <input
              type="text"
              required
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              placeholder="VD: Gói 30 ngày"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white outline-none focus:border-indigo-500"
            />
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
                  setDraft({ ...draft, duration_days: Math.max(1, Number(e.target.value) || 1) })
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
                onChange={(e) => setDraft({ ...draft, sort_order: Number(e.target.value) || 1 })}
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
              placeholder="VD: Liên hệ Admin / 200.000đ"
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
            disabled={saving}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            Lưu gói cước
          </button>
        </form>
      </div>
    </div>
  );
}
