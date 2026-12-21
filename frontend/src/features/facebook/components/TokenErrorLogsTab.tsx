import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  History,
  Lock,
  RefreshCw,
  Search,
  ShieldAlert,
  Trash2,
  UserX,
} from "lucide-react";
import { formatGmt7DateTime } from "../../../shared/utils/datetime";
import { clearTokenErrorLogs, fetchTokenErrorLogs } from "../api";
import type { FbTokenItem } from "../types";

interface TokenErrorLogsTabProps {
  tokens: FbTokenItem[];
}

const EVENT_BADGES: Record<string, { label: string; cls: string }> = {
  page_suspended_purged: {
    label: "Page đình chỉ · Đã tự xóa",
    cls: "border-rose-500/40 bg-rose-500/15 text-rose-200",
  },
  page_suspended_locked: {
    label: "Page đình chỉ · Đã khóa Page",
    cls: "border-orange-500/40 bg-orange-500/15 text-orange-200",
  },
  page_access_lost: {
    label: "Mất quyền trên Page",
    cls: "border-amber-500/40 bg-amber-500/15 text-amber-200",
  },
  token_locked: {
    label: "Token bị khóa",
    cls: "border-red-500/40 bg-red-500/20 text-red-200",
  },
  page_error_368: {
    label: "Cô lập #368 cấp Page",
    cls: "border-sky-500/40 bg-sky-500/15 text-sky-200",
  },
};

const SOURCE_LABELS: Record<string, string> = {
  autopost: "Auto Post",
  analytics_sync: "Đồng bộ Analytics",
  page_refresh: "Làm mới Page",
  token_verify: "Kiểm tra Token",
  manual: "Thủ công",
};

export function TokenErrorLogsTab({ tokens }: TokenErrorLogsTabProps) {
  const queryClient = useQueryClient();
  const [eventType, setEventType] = useState<string>("all");
  const [tokenFilter, setTokenFilter] = useState<string>("all");
  const [search, setSearch] = useState<string>("");

  const logsQuery = useQuery({
    queryKey: ["fb-token-error-logs", eventType, tokenFilter, search],
    queryFn: () =>
      fetchTokenErrorLogs({
        eventType: eventType === "all" ? null : eventType,
        tokenId: tokenFilter === "all" ? null : Number(tokenFilter),
        search,
        limit: 200,
      }),
  });

  const clearMutation = useMutation({
    mutationFn: () => clearTokenErrorLogs(eventType === "all" ? null : eventType),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["fb-token-error-logs"] });
    },
  });

  const data = logsQuery.data;
  const items = data?.items ?? [];

  return (
    <div className="space-y-4">
      {/* KPI strip */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
            <Trash2 className="h-3.5 w-3.5 text-rose-400" />
            Page đình chỉ đã tự xóa
          </div>
          <div className="mt-1 text-2xl font-semibold text-rose-300">
            {data?.purged_pages_count ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
            <Lock className="h-3.5 w-3.5 text-red-400" />
            Lượt khóa Token thật
          </div>
          <div className="mt-1 text-2xl font-semibold text-red-300">
            {data?.token_locked_count ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
            <UserX className="h-3.5 w-3.5 text-amber-400" />
            Mất quyền trên 1 Page
          </div>
          <div className="mt-1 text-2xl font-semibold text-amber-300">
            {data?.access_lost_count ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
            <ShieldAlert className="h-3.5 w-3.5 text-sky-400" />
            Cô lập #368 giữ Token sống
          </div>
          <div className="mt-1 text-2xl font-semibold text-sky-300">
            {data?.page_368_count ?? 0}
          </div>
        </div>
      </div>

      {/* Filter toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên Page, ID, lỗi Meta..."
              className="w-56 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <select
            value={eventType}
            onChange={(e) => setEventType(e.target.value)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Tất cả sự kiện ({data?.total ?? 0})</option>
            <option value="page_suspended_purged">Page đình chỉ · Đã tự xóa</option>
            <option value="page_suspended_locked">Page đình chỉ · Đã khóa Page</option>
            <option value="token_locked">Token bị khóa</option>
            <option value="page_access_lost">Mất quyền trên Page</option>
            <option value="page_error_368">Cô lập #368 cấp Page</option>
          </select>

          <select
            value={tokenFilter}
            onChange={(e) => setTokenFilter(e.target.value)}
            className="max-w-[200px] rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Tất cả Token</option>
            {tokens.map((t) => (
              <option key={t.id} value={String(t.id)}>
                {t.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void logsQuery.refetch()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${logsQuery.isFetching ? "animate-spin" : ""}`} />
            Làm mới
          </button>
          <button
            type="button"
            disabled={clearMutation.isPending || items.length === 0}
            onClick={() => {
              const scope = eventType === "all" ? "toàn bộ nhật ký lỗi" : "các dòng đang lọc";
              if (window.confirm(`Xóa ${scope}?`)) {
                clearMutation.mutate();
              }
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-200 hover:bg-rose-500/20 disabled:opacity-40"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Xóa nhật ký
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
        {logsQuery.isLoading ? (
          <div className="p-8 text-center text-xs text-zinc-400">
            Đang tải lịch sử lỗi Token &amp; Page đình chỉ...
          </div>
        ) : items.length === 0 ? (
          <div className="p-10 text-center text-xs text-zinc-400">
            <History className="mx-auto h-7 w-7 text-zinc-600" />
            <div className="mt-2">Chưa có sự kiện lỗi Token hoặc Page bị đình chỉ nào được ghi nhận.</div>
            <div className="mt-1 text-[11px] text-zinc-500">
              Khi Auto Post / Đồng bộ gặp Page bị đình chỉ (VD: Meta #190 Page not accessible) hoặc Token bị khóa thật, lịch sử sẽ được lưu vĩnh viễn tại đây kể cả sau khi bạn mở khóa Token.
            </div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                  <th className="px-3 py-2.5 font-medium">Thời gian</th>
                  <th className="px-3 py-2.5 font-medium">Loại sự kiện</th>
                  <th className="px-3 py-2.5 font-medium">Fanpage</th>
                  <th className="px-3 py-2.5 font-medium">Token</th>
                  <th className="px-3 py-2.5 font-medium">Lỗi gốc từ Meta &amp; Hành động</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/60">
                {items.map((item) => {
                  const badge = EVENT_BADGES[item.event_type] ?? {
                    label: item.event_type,
                    cls: "border-zinc-700 bg-zinc-800 text-zinc-300",
                  };
                  return (
                    <tr key={item.id} className="align-top hover:bg-zinc-900/70">
                      <td className="whitespace-nowrap px-3 py-2.5 text-[11px] text-zinc-400">
                        <div>{formatGmt7DateTime(item.created_at)}</div>
                        <div className="mt-0.5 text-[10px] text-zinc-500">
                          {SOURCE_LABELS[item.source] ?? item.source}
                          {item.campaign_id ? ` · CD #${item.campaign_id}` : ""}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}
                        >
                          <AlertTriangle className="h-2.5 w-2.5" />
                          {badge.label}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="font-medium text-zinc-100">{item.page_name || "—"}</div>
                        {item.fb_page_id && (
                          <div className="font-mono text-[10px] text-zinc-500">
                            {item.fb_page_id}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-zinc-300">
                        {item.token_name || "—"}
                      </td>
                      <td className="max-w-lg px-3 py-2.5">
                        <div className="text-[11px] text-rose-300">
                          {item.error_code !== null && (
                            <span className="mr-1.5 rounded bg-rose-500/20 px-1 py-0.5 font-mono text-[10px] font-semibold text-rose-200">
                              #{item.error_code}
                              {item.error_subcode ? `.${item.error_subcode}` : ""}
                            </span>
                          )}
                          {item.error_message}
                        </div>
                        {item.action_taken && (
                          <div className="mt-1 text-[11px] text-emerald-300/90">
                            → {item.action_taken}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
