import { useMemo, useState } from "react";
import {
  Ban,
  CalendarPlus,
  Check,
  Loader2,
  Plus,
  Search,
  X,
  XCircle,
} from "lucide-react";
import {
  approveLicense,
  createManualLicense,
  extendLicense,
  rejectLicense,
  revokeLicense,
} from "../api/adminApi";
import type { AdminCredentials, AdminLicenseRecord } from "../types";
import { getDaysLeft, type StatFilterKey } from "./DashboardStats";

interface LicenseTableProps {
  creds: AdminCredentials;
  licenses: AdminLicenseRecord[];
  filterKey: StatFilterKey;
  onRefresh: () => Promise<void>;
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

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  pending: { label: "Chờ duyệt", cls: "bg-sky-500/20 text-sky-300 border-sky-500/40" },
  active: { label: "Hoạt động", cls: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40" },
  expired: { label: "Hết hạn", cls: "bg-amber-500/20 text-amber-300 border-amber-500/40" },
  revoked: { label: "Đã khóa", cls: "bg-rose-500/20 text-rose-300 border-rose-500/40" },
  rejected: { label: "Từ chối", cls: "bg-zinc-700/60 text-zinc-300 border-zinc-600" },
  unlicensed: { label: "Chưa kích hoạt", cls: "bg-zinc-800 text-zinc-400 border-zinc-700" },
};

type ActionModalState =
  | { kind: "approve"; rec: AdminLicenseRecord; days: number; note: string }
  | { kind: "extend"; rec: AdminLicenseRecord; days: number; note: string }
  | { kind: "revoke"; rec: AdminLicenseRecord; note: string }
  | { kind: "reject"; rec: AdminLicenseRecord; note: string }
  | {
      kind: "manual";
      machine_id: string;
      user_name: string;
      contact: string;
      duration_days: number;
      app_edition: string;
      admin_note: string;
    };

export function LicenseTable({
  creds,
  licenses,
  filterKey,
  onRefresh,
  onBanner,
}: LicenseTableProps) {
  const [search, setSearch] = useState("");
  const [modal, setModal] = useState<ActionModalState | null>(null);
  const [busy, setBusy] = useState(false);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return licenses
      .filter((l) => {
        if (filterKey === "pending") {
          if (l.status !== "pending" && !l.pending_renewal_plan) return false;
        } else if (filterKey === "active") {
          if (l.status !== "active") return false;
        } else if (filterKey === "expiring") {
          const d = getDaysLeft(l.expires_at);
          if (l.status !== "active" || d === null || d > 3) return false;
        } else if (filterKey === "inactive") {
          if (!["expired", "revoked", "rejected"].includes(l.status)) return false;
        }
        if (!q) return true;
        return (
          l.machine_id.toLowerCase().includes(q) ||
          l.user_name.toLowerCase().includes(q) ||
          l.contact.toLowerCase().includes(q) ||
          l.device_name.toLowerCase().includes(q) ||
          l.app_edition.toLowerCase().includes(q)
        );
      })
      .sort((a, b) => {
        const aUrgent = a.status === "pending" || Boolean(a.pending_renewal_plan) ? 1 : 0;
        const bUrgent = b.status === "pending" || Boolean(b.pending_renewal_plan) ? 1 : 0;
        if (aUrgent !== bUrgent) return bUrgent - aUrgent;
        return (b.requested_at || b.activated_at || "").localeCompare(
          a.requested_at || a.activated_at || "",
        );
      });
  }, [licenses, filterKey, search]);

  const handleConfirmModal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!modal) return;
    setBusy(true);
    try {
      if (modal.kind === "approve") {
        await approveLicense(creds, modal.rec.machine_id, modal.days, modal.note);
        onBanner("ok", `Đã duyệt +${modal.days} ngày cho máy ${modal.rec.machine_id}.`);
      } else if (modal.kind === "extend") {
        await extendLicense(creds, modal.rec.machine_id, modal.days, modal.note);
        onBanner("ok", `Đã gia hạn +${modal.days} ngày cho máy ${modal.rec.machine_id}.`);
      } else if (modal.kind === "revoke") {
        await revokeLicense(creds, modal.rec.machine_id, modal.note);
        onBanner("ok", `Đã khóa/thu hồi bản quyền máy ${modal.rec.machine_id}.`);
      } else if (modal.kind === "reject") {
        await rejectLicense(creds, modal.rec.machine_id, modal.note);
        onBanner("ok", `Đã từ chối yêu cầu của máy ${modal.rec.machine_id}.`);
      } else if (modal.kind === "manual") {
        await createManualLicense(creds, {
          machine_id: modal.machine_id.trim().toUpperCase(),
          user_name: modal.user_name.trim(),
          contact: modal.contact.trim(),
          duration_days: modal.duration_days,
          app_edition: modal.app_edition,
          admin_note: modal.admin_note.trim(),
        });
        onBanner("ok", `Đã cấp thủ công ${modal.duration_days} ngày cho ${modal.machine_id.toUpperCase()}.`);
      }
      setModal(null);
      await onRefresh();
    } catch (err) {
      onBanner("error", err instanceof Error ? err.message : "Thao tác thất bại.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative min-w-[260px] flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-zinc-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tìm theo mã máy, tên người dùng, Zalo/SĐT..."
            className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-2 pl-9 pr-3 text-xs text-white placeholder-zinc-500 outline-none focus:border-indigo-500"
          />
        </div>

        <button
          type="button"
          onClick={() =>
            setModal({
              kind: "manual",
              machine_id: "",
              user_name: "",
              contact: "",
              duration_days: 30,
              app_edition: "lite",
              admin_note: "",
            })
          }
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
        >
          <Plus className="h-4 w-4" />
          Cấp bản quyền thủ công
        </button>
      </div>

      <div className="overflow-x-auto rounded-xl border border-zinc-800 bg-zinc-900/40">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-zinc-800 bg-zinc-900/80 text-[11px] uppercase tracking-wider text-zinc-400">
            <tr>
              <th className="px-4 py-3">Người dùng &amp; Liên hệ</th>
              <th className="px-4 py-3">Mã máy / Phiên bản</th>
              <th className="px-4 py-3">Gói &amp; Trạng thái</th>
              <th className="px-4 py-3">Thời hạn</th>
              <th className="px-4 py-3">Ghi chú</th>
              <th className="px-4 py-3 text-right">Thao tác</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-800/70">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-zinc-500">
                  Không có thiết bị nào khớp bộ lọc hiện tại.
                </td>
              </tr>
            ) : (
              filtered.map((rec) => {
                const badge = STATUS_BADGE[rec.status] ?? STATUS_BADGE.unlicensed;
                const daysLeft = getDaysLeft(rec.expires_at);
                const needsApproval = rec.status === "pending" || Boolean(rec.pending_renewal_plan);

                return (
                  <tr key={rec.machine_id} className="hover:bg-zinc-900/60">
                    <td className="px-4 py-3 align-top">
                      <div className="font-semibold text-white">
                        {rec.user_name || "Chưa đặt tên"}
                      </div>
                      <div className="text-zinc-400">{rec.contact || "—"}</div>
                      <div className="mt-0.5 text-[11px] text-zinc-500">
                        Gửi: {fmtDate(rec.requested_at)}
                      </div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <div className="font-mono font-semibold text-indigo-300">
                        {rec.machine_id}
                      </div>
                      <div className="text-zinc-400">{rec.device_name || "—"}</div>
                      <div className="mt-0.5 text-[11px] text-zinc-500">
                        {(rec.app_edition || "lite").toUpperCase()}{" "}
                        {rec.app_version ? `v${rec.app_version}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <span
                        className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badge.cls}`}
                      >
                        {badge.label}
                      </span>
                      <div className="mt-1 text-zinc-300">
                        {rec.plan_name || rec.plan_code || "—"}{" "}
                        {rec.plan_days ? `(${rec.plan_days}d)` : ""}
                      </div>
                      {rec.pending_renewal_plan && (
                        <div className="mt-1 inline-flex rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                          Xin gia hạn +{rec.pending_renewal_days}d
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 align-top">
                      {rec.status === "active" && daysLeft !== null ? (
                        <div
                          className={`font-semibold ${
                            daysLeft <= 3 ? "text-amber-300" : "text-emerald-300"
                          }`}
                        >
                          Còn {daysLeft} ngày
                        </div>
                      ) : (
                        <div className="text-zinc-500">—</div>
                      )}
                      <div className="text-[11px] text-zinc-400">
                        Hết hạn: {fmtDate(rec.expires_at)}
                      </div>
                      <div className="text-[11px] text-zinc-500">
                        Online: {fmtDate(rec.last_seen_at)}
                      </div>
                    </td>
                    <td className="max-w-[220px] px-4 py-3 align-top text-[11px]">
                      {rec.user_note && (
                        <div className="text-zinc-300">
                          <span className="text-zinc-500">Khách:</span> {rec.user_note}
                        </div>
                      )}
                      {rec.admin_note && (
                        <div className="mt-1 text-amber-300">
                          <span className="text-zinc-500">Admin:</span> {rec.admin_note}
                        </div>
                      )}
                      {!rec.user_note && !rec.admin_note && (
                        <span className="text-zinc-600">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 align-top text-right">
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {needsApproval && (
                          <button
                            type="button"
                            onClick={() =>
                              setModal({
                                kind: "approve",
                                rec,
                                days: rec.pending_renewal_days || rec.plan_days || 30,
                                note: rec.admin_note || "",
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                          >
                            <Check className="h-3.5 w-3.5" />
                            Duyệt
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            setModal({
                              kind: "extend",
                              rec,
                              days: 30,
                              note: rec.admin_note || "",
                            })
                          }
                          className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
                        >
                          <CalendarPlus className="h-3.5 w-3.5" />
                          Gia hạn
                        </button>
                        {needsApproval && (
                          <button
                            type="button"
                            onClick={() =>
                              setModal({ kind: "reject", rec, note: rec.admin_note || "" })
                            }
                            className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-800 px-2.5 py-1 text-[11px] font-medium text-zinc-300 hover:bg-zinc-700"
                          >
                            <XCircle className="h-3.5 w-3.5" />
                            Từ chối
                          </button>
                        )}
                        {rec.status !== "revoked" && (
                          <button
                            type="button"
                            onClick={() =>
                              setModal({ kind: "revoke", rec, note: rec.admin_note || "" })
                            }
                            className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/25"
                          >
                            <Ban className="h-3.5 w-3.5" />
                            Khóa
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Action Modal */}
      {modal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-900 p-5 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                {modal.kind === "approve"
                  ? `Duyệt kích hoạt — ${modal.rec.machine_id}`
                  : modal.kind === "extend"
                    ? `Gia hạn thêm — ${modal.rec.machine_id}`
                    : modal.kind === "revoke"
                      ? `Thu hồi / Khóa máy — ${modal.rec.machine_id}`
                      : modal.kind === "reject"
                        ? `Từ chối yêu cầu — ${modal.rec.machine_id}`
                        : "Cấp bản quyền thủ công"}
              </h3>
              <button
                type="button"
                onClick={() => setModal(null)}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={(e) => void handleConfirmModal(e)} className="mt-4 space-y-3">
              {modal.kind === "manual" && (
                <>
                  <div>
                    <label className="mb-1 block text-xs text-zinc-400">Mã máy (Machine ID) *</label>
                    <input
                      type="text"
                      required
                      value={modal.machine_id}
                      onChange={(e) => setModal({ ...modal, machine_id: e.target.value })}
                      placeholder="ART-XXXX-XXXX-XXXX"
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-white outline-none focus:border-indigo-500"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="mb-1 block text-xs text-zinc-400">Tên khách hàng</label>
                      <input
                        type="text"
                        value={modal.user_name}
                        onChange={(e) => setModal({ ...modal, user_name: e.target.value })}
                        placeholder="Nguyễn Văn A"
                        className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs text-zinc-400">Zalo / SĐT</label>
                      <input
                        type="text"
                        value={modal.contact}
                        onChange={(e) => setModal({ ...modal, contact: e.target.value })}
                        placeholder="0909xxxxxx"
                        className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="mb-1 block text-xs text-zinc-400">Số ngày cấp *</label>
                      <input
                        type="number"
                        min={1}
                        required
                        value={modal.duration_days}
                        onChange={(e) =>
                          setModal({ ...modal, duration_days: Number(e.target.value) || 30 })
                        }
                        className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs text-zinc-400">Phiên bản</label>
                      <select
                        value={modal.app_edition}
                        onChange={(e) => setModal({ ...modal, app_edition: e.target.value })}
                        className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                      >
                        <option value="lite">Lite</option>
                        <option value="full">Full</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-zinc-400">Ghi chú Admin</label>
                    <input
                      type="text"
                      value={modal.admin_note}
                      onChange={(e) => setModal({ ...modal, admin_note: e.target.value })}
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                    />
                  </div>
                </>
              )}

              {(modal.kind === "approve" || modal.kind === "extend") && (
                <>
                  <div>
                    <label className="mb-1 block text-xs text-zinc-400">
                      Số ngày cộng thêm
                    </label>
                    <div className="mb-2 flex gap-1.5">
                      {[7, 30, 90, 365].map((preset) => (
                        <button
                          key={preset}
                          type="button"
                          onClick={() => setModal({ ...modal, days: preset })}
                          className={`rounded-md border px-2.5 py-1 text-[11px] font-medium ${
                            modal.days === preset
                              ? "border-indigo-500 bg-indigo-500/20 text-indigo-200"
                              : "border-zinc-700 bg-zinc-950 text-zinc-400 hover:text-white"
                          }`}
                        >
                          +{preset} ngày
                        </button>
                      ))}
                    </div>
                    <input
                      type="number"
                      min={1}
                      required
                      value={modal.days}
                      onChange={(e) =>
                        setModal({ ...modal, days: Math.max(1, Number(e.target.value) || 1) })
                      }
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-zinc-400">Ghi chú Admin</label>
                    <input
                      type="text"
                      value={modal.note}
                      onChange={(e) => setModal({ ...modal, note: e.target.value })}
                      placeholder="VD: Đã nhận thanh toán gói 30 ngày"
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                    />
                  </div>
                </>
              )}

              {(modal.kind === "revoke" || modal.kind === "reject") && (
                <div>
                  <label className="mb-1 block text-xs text-zinc-400">
                    Lý do (hiển thị cho người dùng trên app)
                  </label>
                  <textarea
                    rows={3}
                    value={modal.note}
                    onChange={(e) => setModal({ ...modal, note: e.target.value })}
                    placeholder={
                      modal.kind === "revoke"
                        ? "VD: Tạm khóa theo yêu cầu / đổi thiết bị..."
                        : "VD: Chưa nhận được xác nhận thanh toán..."
                    }
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-indigo-500"
                  />
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModal(null)}
                  className="rounded-lg border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-700"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white disabled:opacity-50 ${
                    modal.kind === "revoke" || modal.kind === "reject"
                      ? "bg-rose-600 hover:bg-rose-500"
                      : "bg-indigo-600 hover:bg-indigo-500"
                  }`}
                >
                  {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Xác nhận
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
