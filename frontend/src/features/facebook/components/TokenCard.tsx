import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  BarChart3,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Lock,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Star,
  Trash2,
  Unlock,
  UserPlus,
  XCircle,
} from "lucide-react";
import { formatGmt7DateLabel, formatGmt7DateTime } from "../../../shared/utils/datetime";
import { fetchTokenPages, toggleTokenPage } from "../api";
import type { FbTokenItem } from "../types";

export function formatVnDateTime(iso: string | null): string {
  return formatGmt7DateTime(iso, true);
}

interface TokenCardProps {
  token: FbTokenItem;
  selected: boolean;
  onToggleSelect: (id: number) => void;
  onPromotePrimary: (tokenId: number) => void;
  onSync: (tokenId: number) => void;
  onOpenAssignPages?: (tokenId: number) => void;
  onOpenVerify: (token: FbTokenItem, unlockFirst?: boolean) => void;
  onLock: (tokenId: number) => void;
  onUnlockOnly: (tokenId: number) => void;
  onResetDailyUsage?: (tokenId: number) => void;
  onDelete: (token: FbTokenItem) => void;
  isSyncing: boolean;
  isPromoting?: boolean;
  isResettingDaily?: boolean;
}

export function TokenCard({
  token,
  selected,
  onToggleSelect,
  onPromotePrimary,
  onSync,
  onOpenAssignPages,
  onOpenVerify,
  onLock,
  onUnlockOnly,
  onResetDailyUsage,
  onDelete,
  isSyncing,
  isPromoting = false,
  isResettingDaily = false,
}: TokenCardProps) {
  const [expanded, setExpanded] = useState(false);
  const queryClient = useQueryClient();

  const pagesQuery = useQuery({
    queryKey: ["fb-token-pages", token.id],
    queryFn: () => fetchTokenPages(token.id),
    enabled: expanded,
  });

  const togglePageMutation = useMutation({
    mutationFn: ({ pageId, isEnabled }: { pageId: number; isEnabled: boolean }) =>
      toggleTokenPage(token.id, pageId, isEnabled),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["fb-token-pages", token.id] });
      void queryClient.invalidateQueries({ queryKey: ["fb-tokens"] });
      void queryClient.invalidateQueries({ queryKey: ["fb-pages-overview"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    },
  });

  return (
    <div
      className={`rounded-xl border transition ${
        token.is_locked
          ? "border-rose-500/40 bg-rose-950/15"
          : selected
            ? "border-indigo-500/60 bg-indigo-950/15"
            : "border-zinc-800 bg-zinc-900/60"
      }`}
    >
      <div className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <input
              type="checkbox"
              checked={selected}
              onChange={() => onToggleSelect(token.id)}
              className="mt-1 h-4 w-4 rounded border-zinc-600 bg-zinc-950 text-indigo-600"
              title="Chọn để kiểm tra hàng loạt"
            />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-white">{token.name}</h3>
                {token.app_label && (
                  <span className="rounded bg-zinc-800 px-2 py-0.5 text-[11px] text-zinc-300">
                    App: {token.app_label}
                  </span>
                )}
                {token.is_locked ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2 py-0.5 text-[11px] font-semibold text-rose-300">
                    <Lock className="h-3 w-3" />
                    Đã khóa
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                    Hoạt động
                  </span>
                )}
                {token.used_today ? (
                  <span
                    title={`Token đã chạy lượt đăng hôm nay (${formatGmt7DateLabel(token.last_auto_post_date)} GMT+7${token.last_auto_post_campaign_id ? ` · Chiến dịch #${token.last_auto_post_campaign_id}` : ""}). Tự mở lại lúc 00:00 ngày mai (GMT+7).`}
                    className="inline-flex items-center gap-1 rounded-full border border-amber-500/35 bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300"
                  >
                    <CalendarClock className="h-3 w-3" />
                    Đã dùng hôm nay
                    {token.last_auto_post_campaign_id ? ` (#${token.last_auto_post_campaign_id})` : ""}
                  </span>
                ) : token.last_auto_post_date ? (
                  <span
                    title={`Lần đăng bài gần nhất: ${formatGmt7DateLabel(token.last_auto_post_date)} (GMT+7)`}
                    className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-800/80 px-2 py-0.5 text-[11px] text-zinc-300"
                  >
                    Nghỉ {token.days_rested ?? 1} ngày ({formatGmt7DateLabel(token.last_auto_post_date)})
                  </span>
                ) : null}
                {token.used_today && onResetDailyUsage && (
                  <button
                    type="button"
                    onClick={() => onResetDailyUsage(token.id)}
                    disabled={isResettingDaily}
                    title="Reset cờ 'Đã dùng hôm nay' để cho phép Token này đăng tiếp trong hôm nay (GMT+7)"
                    className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-zinc-950/70 px-2 py-0.5 text-[10px] font-medium text-amber-200 hover:bg-amber-500/20 disabled:opacity-50"
                  >
                    <RotateCcw className="h-2.5 w-2.5" />
                    Reset lượt
                  </button>
                )}
              </div>

              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-400">
                <span className="font-mono text-zinc-300">{token.masked_token}</span>
                <span>BM: {token.fb_user_name ?? "—"}</span>
                <span>
                  Fanpage:{" "}
                  <strong className="text-zinc-200">
                    {token.enabled_page_count}/{token.page_count}
                  </strong>{" "}
                  đang bật
                </span>
                <span>Quét: {formatVnDateTime(token.last_synced_at)}</span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {!token.is_locked && (
              <>
                {token.page_count > 0 && (
                  <button
                    type="button"
                    onClick={() => onPromotePrimary(token.id)}
                    disabled={isPromoting}
                    title="Đặt Token này làm Token Chính (#1) cho tất cả Fanpage nó quản lý"
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
                  >
                    <Star className="h-3.5 w-3.5" />
                    Đặt làm Chính
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onOpenVerify(token, false)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600/90 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Kiểm tra
                </button>
                <button
                  type="button"
                  onClick={() => onSync(token.id)}
                  disabled={isSyncing}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${isSyncing ? "animate-spin" : ""}`} />
                  Quét Page
                </button>
                {onOpenAssignPages && (
                  <button
                    type="button"
                    onClick={() => onOpenAssignPages(token.id)}
                    title="Gán thêm Fanpage từ BM vào System User Token này"
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25"
                  >
                    <UserPlus className="h-3.5 w-3.5" />
                    Thêm Page
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onLock(token.id)}
                  title="Khóa thủ công Token này"
                  className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:border-amber-500/40 hover:bg-amber-500/10 hover:text-amber-300"
                >
                  <Lock className="h-3.5 w-3.5" />
                </button>
              </>
            )}

            <button
              type="button"
              onClick={() => setExpanded((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
            >
              <span>Page ({token.page_count})</span>
              {expanded ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>

            <button
              type="button"
              onClick={() => onDelete(token)}
              title="Xóa Token"
              className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:border-rose-500/40 hover:bg-rose-500/10 hover:text-rose-300"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Locked Alert Banner */}
        {token.is_locked && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-xs">
            <div className="space-y-0.5 text-rose-200">
              <div className="font-medium text-rose-300">
                Token đã bị khóa lúc {formatVnDateTime(token.locked_at)}
              </div>
              {token.lock_reason && (
                <div className="text-rose-200/85">Lý do: {token.lock_reason}</div>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => onUnlockOnly(token.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/40 bg-zinc-950/70 px-3 py-1.5 font-medium text-rose-200 hover:bg-zinc-900"
              >
                <Unlock className="h-3.5 w-3.5" />
                Mở khóa
              </button>
              <button
                type="button"
                onClick={() => onOpenVerify(token, true)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                Mở khóa &amp; Kiểm tra lại
              </button>
            </div>
          </div>
        )}

        {/* Capability Status Badges */}
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
          <CapabilityBadge
            icon={<Send className="h-3.5 w-3.5" />}
            label="Đăng bài thật"
            status={token.post_check_status}
            tooltip={token.post_check_message}
            checkedAt={token.post_checked_at}
          />
          <CapabilityBadge
            icon={<BarChart3 className="h-3.5 w-3.5" />}
            label="Thống kê Page"
            status={token.insights_check_status}
            tooltip={token.insights_check_message}
            checkedAt={token.insights_checked_at}
          />
          {token.missing_recommended_scopes.length > 0 && (
            <span
              className="inline-flex items-center gap-1 rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-300"
              title={`Thiếu quyền khuyến nghị: ${token.missing_recommended_scopes.join(", ")}`}
            >
              <AlertTriangle className="h-3 w-3" />
              Thiếu quyền: {token.missing_recommended_scopes.join(", ")}
            </span>
          )}
        </div>
      </div>

      {/* Expandable Pages Table */}
      {expanded && (
        <div className="border-t border-zinc-800/80 bg-zinc-950/60 p-4">
          {pagesQuery.isLoading ? (
            <div className="text-xs text-zinc-400">Đang tải danh sách Fanpage...</div>
          ) : (pagesQuery.data ?? []).length === 0 ? (
            <div className="text-xs text-zinc-400">
              Token này chưa quản lý Fanpage nào. Hãy kiểm tra phần Chỉ định tài sản trong Meta BM rồi bấm Quét Page.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-zinc-800 text-zinc-400">
                    <th className="pb-2 pr-3 font-medium">Fanpage</th>
                    <th className="pb-2 pr-3 font-medium">Vai trò trên Page</th>
                    <th className="pb-2 pr-3 font-medium">Page ID</th>
                    <th className="pb-2 pr-3 font-medium">Followers</th>
                    <th className="pb-2 pr-3 font-medium">Quyền BM (tasks)</th>
                    <th className="pb-2 text-right font-medium">Trạng thái</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {(pagesQuery.data ?? []).map((p) => (
                    <tr key={p.link_id} className="hover:bg-zinc-900/50">
                      <td className="py-2 pr-3">
                        <div className="flex items-center gap-2">
                          {p.avatar_url ? (
                            <img
                              src={p.avatar_url}
                              alt=""
                              className="h-7 w-7 rounded-full object-cover"
                            />
                          ) : (
                            <div className="flex h-7 w-7 items-center justify-center rounded-full bg-zinc-800 text-[10px] font-semibold text-zinc-300">
                              {p.name.slice(0, 2).toUpperCase()}
                            </div>
                          )}
                          <div>
                            <div className="font-medium text-zinc-100">{p.name}</div>
                            {p.category && (
                              <div className="text-[11px] text-zinc-500">{p.category}</div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="py-2 pr-3">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            p.priority <= 1
                              ? "bg-emerald-500/15 text-emerald-300"
                              : "bg-sky-500/15 text-sky-300"
                          }`}
                        >
                          #{p.priority} {p.role_label}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-zinc-400">{p.fb_page_id}</td>
                      <td className="py-2 pr-3 text-zinc-300">
                        {p.followers_count.toLocaleString("vi-VN")}
                      </td>
                      <td className="py-2 pr-3">
                        <div className="flex flex-wrap gap-1">
                          {p.tasks.slice(0, 4).map((t) => (
                            <span
                              key={t}
                              className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300"
                            >
                              {t}
                            </span>
                          ))}
                          {p.tasks.length > 4 && (
                            <span className="text-[10px] text-zinc-500">
                              +{p.tasks.length - 4}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-2 text-right">
                        <button
                          type="button"
                          onClick={() =>
                            togglePageMutation.mutate({
                              pageId: p.page_id,
                              isEnabled: !p.is_enabled,
                            })
                          }
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                            p.is_enabled
                              ? "bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25"
                              : "bg-zinc-800 text-zinc-400 hover:bg-zinc-700"
                          }`}
                        >
                          {p.is_enabled ? "Đang bật" : "Đã tắt"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function CapabilityBadge({
  icon,
  label,
  status,
  tooltip,
  checkedAt,
}: {
  icon: React.ReactNode;
  label: string;
  status: string;
  tooltip: string | null;
  checkedAt: string | null;
}) {
  const isPassed = status === "passed";
  const isFailed = status === "failed";
  const titleText = [
    tooltip ?? "Chưa chạy kiểm tra",
    checkedAt ? `Kiểm tra lúc: ${formatVnDateTime(checkedAt)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <span
      title={titleText}
      className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-medium ${
        isPassed
          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
          : isFailed
            ? "border-rose-500/35 bg-rose-500/10 text-rose-300"
            : "border-zinc-800 bg-zinc-900 text-zinc-400"
      }`}
    >
      {icon}
      <span>{label}:</span>
      {isPassed ? (
        <span className="inline-flex items-center gap-0.5">
          <CheckCircle2 className="h-3 w-3" /> OK
        </span>
      ) : isFailed ? (
        <span className="inline-flex items-center gap-0.5">
          <XCircle className="h-3 w-3" /> Lỗi
        </span>
      ) : (
        <span>Chưa test</span>
      )}
    </span>
  );
}
