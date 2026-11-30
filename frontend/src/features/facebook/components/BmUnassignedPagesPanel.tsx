import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  Loader2,
  RotateCcw,
  Search,
  Send,
  Users,
} from "lucide-react";
import {
  bulkAssignBmPages,
  bulkSetBmPagesExcluded,
  fetchBmPages,
  setBmPageExcluded,
} from "../api";
import type { BmPagesBatchResult, BmSystemUser } from "../types";

type PageSubFilter = "unassigned" | "excluded" | "assigned" | "all";

interface BmUnassignedPagesPanelProps {
  bmId: number;
  systemUsers: BmSystemUser[];
  unassignedCount: number;
  excludedCount: number;
}

export function BmUnassignedPagesPanel({
  bmId,
  systemUsers,
  unassignedCount,
  excludedCount,
}: BmUnassignedPagesPanelProps) {
  const queryClient = useQueryClient();
  const [filterMode, setFilterMode] = useState<PageSubFilter>("unassigned");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<"followers_desc" | "followers_asc" | "name_asc">(
    "followers_desc",
  );
  const [selectedPageIds, setSelectedPageIds] = useState<string[]>([]);
  const [targetSuId, setTargetSuId] = useState<string>("");
  const [delaySeconds, setDelaySeconds] = useState<string>("2.5");
  const [batchResult, setBatchResult] = useState<BmPagesBatchResult | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (!targetSuId && systemUsers.length > 0) {
      const firstEmp = systemUsers.find((s) => s.role !== "ADMIN") ?? systemUsers[0];
      setTargetSuId(firstEmp.fb_system_user_id);
    }
  }, [targetSuId, systemUsers]);

  const pagesQuery = useQuery({
    queryKey: ["fb-bm-pages", bmId, filterMode, search, sortBy],
    queryFn: () =>
      fetchBmPages(bmId, {
        assignmentFilter: filterMode,
        search,
        sortBy,
      }),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-connections"] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-pages", bmId] });
    void queryClient.invalidateQueries({ queryKey: ["fb-bm-system-users", bmId] });
  };

  const toggleExcludeMutation = useMutation({
    mutationFn: (args: { fbPageId: string; exclude: boolean }) =>
      setBmPageExcluded(bmId, args.fbPageId, { exclude: args.exclude }),
    onSuccess: (page) => {
      setSelectedPageIds((prev) => prev.filter((id) => id !== page.fb_page_id));
      setNotice({
        tone: "ok",
        text: page.is_excluded
          ? `Đã loại '${page.name}' khỏi danh sách sẵn sàng (chỉ ẩn trong app).`
          : `Đã khôi phục '${page.name}' về danh sách BM.`,
      });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const bulkExcludeMutation = useMutation({
    mutationFn: (exclude: boolean) =>
      bulkSetBmPagesExcluded(bmId, { fb_page_ids: selectedPageIds, exclude }),
    onSuccess: (res, exclude) => {
      setSelectedPageIds([]);
      setNotice({
        tone: "ok",
        text: exclude
          ? `Đã loại ${res.updated_count} Page khỏi danh sách BM sẵn sàng (chỉ trong hệ thống).`
          : `Đã khôi phục ${res.updated_count} Page.`,
      });
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const bulkAssignMutation = useMutation({
    mutationFn: () => {
      if (!targetSuId) throw new Error("Hãy chọn System User đích trước khi gán.");
      return bulkAssignBmPages(bmId, {
        fb_system_user_id: targetSuId,
        fb_page_ids: selectedPageIds,
        delay_seconds: Math.max(0, Number(delaySeconds) || 0),
      });
    },
    onSuccess: (res) => {
      setBatchResult(res);
      setSelectedPageIds([]);
      invalidate();
    },
    onError: (err: Error) => setNotice({ tone: "error", text: err.message }),
  });

  const pages = pagesQuery.data ?? [];
  const allSelected =
    pages.length > 0 && pages.every((p) => selectedPageIds.includes(p.fb_page_id));

  const toggleAll = () => {
    if (allSelected) {
      setSelectedPageIds([]);
    } else {
      setSelectedPageIds(pages.map((p) => p.fb_page_id));
    }
  };

  const toggleOne = (pid: string) => {
    setSelectedPageIds((prev) =>
      prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid],
    );
  };

  return (
    <div className="space-y-4">
      {/* Sub-filter & Search */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { id: "unassigned" as const, label: `Chưa chỉ định (${unassignedCount})` },
            { id: "excluded" as const, label: `Đã loại (${excludedCount})` },
            { id: "assigned" as const, label: "Đã gán System User" },
            { id: "all" as const, label: "Tất cả" },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                setFilterMode(tab.id);
                setSelectedPageIds([]);
              }}
              className={`rounded-xl px-3 py-1.5 text-xs font-medium transition ${
                filterMode === tab.id
                  ? "bg-indigo-600 text-white"
                  : "bg-zinc-900 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên Page, Page ID..."
              className="w-52 rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-3 text-xs text-white outline-none focus:border-indigo-500"
            />
          </div>
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
            className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 outline-none focus:border-indigo-500"
          >
            <option value="followers_desc">Followers: Cao → Thấp</option>
            <option value="followers_asc">Followers: Thấp → Cao</option>
            <option value="name_asc">Tên A → Z</option>
          </select>
        </div>
      </div>

      {/* Action bar for selected pages */}
      {selectedPageIds.length > 0 && (
        <div className="space-y-2 rounded-2xl border border-indigo-500/40 bg-indigo-950/20 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-xs font-semibold text-white">
              Đã chọn <span className="text-indigo-300">{selectedPageIds.length}</span> Fanpage
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {filterMode !== "excluded" ? (
                <>
                  <div className="flex items-center gap-1.5 text-xs text-zinc-300">
                    <Users className="h-3.5 w-3.5 text-indigo-400" />
                    <select
                      value={targetSuId}
                      onChange={(e) => setTargetSuId(e.target.value)}
                      className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-white"
                    >
                      {systemUsers.map((su) => (
                        <option key={su.fb_system_user_id} value={su.fb_system_user_id}>
                          {su.name} ({su.role} · {su.pages_count} Page)
                        </option>
                      ))}
                    </select>
                  </div>

                  <label className="flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-300">
                    <Clock className="h-3 w-3 text-amber-400" />
                    <span>Delay (s):</span>
                    <input
                      type="number"
                      step="0.5"
                      min="0"
                      max="15"
                      value={delaySeconds}
                      onChange={(e) => setDelaySeconds(e.target.value)}
                      className="w-11 bg-transparent text-center text-white outline-none"
                    />
                  </label>

                  <button
                    type="button"
                    disabled={bulkAssignMutation.isPending || !targetSuId}
                    onClick={() => bulkAssignMutation.mutate()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    {bulkAssignMutation.isPending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Send className="h-3.5 w-3.5" />
                    )}
                    Gán cho System User
                  </button>

                  <button
                    type="button"
                    disabled={bulkExcludeMutation.isPending}
                    onClick={() => bulkExcludeMutation.mutate(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
                  >
                    <Ban className="h-3.5 w-3.5" />
                    Loại khỏi list
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  disabled={bulkExcludeMutation.isPending}
                  onClick={() => bulkExcludeMutation.mutate(false)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Khôi phục {selectedPageIds.length} Page
                </button>
              )}
            </div>
          </div>

          {selectedPageIds.length > 10 && filterMode !== "excluded" && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-200">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
              <span>
                Bạn đang chọn <strong>{selectedPageIds.length} Page (&gt;10 Page)</strong>. Hệ thống khuyên mỗi đợt ≤10 Page và sẽ chạy giãn cách{" "}
                <strong>{delaySeconds}s/Page</strong>, tự dừng ngay lập tức nếu Meta trả lỗi #368.
              </span>
            </div>
          )}
        </div>
      )}

      {notice && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs ${
            notice.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          {notice.tone === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{notice.text}</span>
        </div>
      )}

      {batchResult && (
        <div
          className={`space-y-2 rounded-xl border p-3.5 text-xs ${
            batchResult.stopped_due_to_block
              ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
              : "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
          }`}
        >
          <div className="flex items-center justify-between font-semibold">
            <span>
              Kết quả gán cho {batchResult.system_user_name}: Thành công{" "}
              {batchResult.succeeded_count}/{batchResult.total_requested}
              {batchResult.failed_count > 0 ? ` · Lỗi: ${batchResult.failed_count}` : ""}
              {batchResult.stopped_count > 0 ? ` · Dừng an toàn: ${batchResult.stopped_count}` : ""}
            </span>
            <button
              type="button"
              onClick={() => setBatchResult(null)}
              className="text-[11px] opacity-80 hover:opacity-100"
            >
              Đóng
            </button>
          </div>
          {batchResult.stop_reason && <p>{batchResult.stop_reason}</p>}
          <div className="max-h-36 space-y-1 overflow-y-auto pt-1 text-[11px]">
            {batchResult.results.map((r) => (
              <div key={r.fb_page_id} className="flex items-center justify-between gap-2">
                <span className="truncate">{r.page_name}</span>
                <span
                  className={
                    r.status === "succeeded"
                      ? "text-emerald-300"
                      : r.status === "failed"
                        ? "text-rose-300"
                        : "text-amber-300"
                  }
                >
                  {r.message}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Pages Table */}
      <div className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50">
        {pagesQuery.isLoading ? (
          <div className="flex items-center justify-center py-10 text-xs text-zinc-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải danh sách Page BM...
          </div>
        ) : pages.length === 0 ? (
          <div className="p-8 text-center text-xs text-zinc-400">
            Không có Fanpage nào trong bộ lọc này.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/60 text-[11px] text-zinc-400">
                  <th className="w-10 px-3 py-2.5">
                    <input
                      type="checkbox"
                      checked={allSelected}
                      onChange={toggleAll}
                      className="h-3.5 w-3.5 accent-indigo-500"
                    />
                  </th>
                  <th className="px-3 py-2.5 font-medium">Fanpage</th>
                  <th className="px-3 py-2.5 font-medium">Followers (FL)</th>
                  <th className="px-3 py-2.5 font-medium">Loại</th>
                  <th className="px-3 py-2.5 font-medium">Đang chỉ định</th>
                  <th className="px-3 py-2.5 text-right font-medium">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {pages.map((p) => {
                  const checked = selectedPageIds.includes(p.fb_page_id);
                  return (
                    <tr key={p.fb_page_id} className="hover:bg-zinc-900/70">
                      <td className="px-3 py-2.5">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleOne(p.fb_page_id)}
                          className="h-3.5 w-3.5 accent-indigo-500"
                        />
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-2.5">
                          {p.avatar_url ? (
                            <img
                              src={p.avatar_url}
                              alt=""
                              className="h-8 w-8 rounded-full object-cover"
                            />
                          ) : (
                            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-zinc-800 text-[10px] font-semibold text-zinc-300">
                              {p.name.slice(0, 2).toUpperCase()}
                            </div>
                          )}
                          <div>
                            <div className="font-medium text-zinc-100">{p.name}</div>
                            <div className="font-mono text-[10px] text-zinc-500">
                              {p.fb_page_id}
                              {p.category ? ` · ${p.category}` : ""}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 font-semibold text-sky-300">
                        {p.followers_count.toLocaleString("vi-VN")} fl
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-300">
                          {p.ownership_type === "owned" ? "Sở hữu" : "Đối tác"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        {p.assigned_users.length === 0 ? (
                          <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[10px] text-amber-300">
                            Chưa chỉ định
                          </span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {p.assigned_users.map((au) => (
                              <span
                                key={au.fb_system_user_id}
                                className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-200"
                              >
                                {au.name}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        {p.is_excluded ? (
                          <button
                            type="button"
                            disabled={toggleExcludeMutation.isPending}
                            onClick={() =>
                              toggleExcludeMutation.mutate({ fbPageId: p.fb_page_id, exclude: false })
                            }
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/15 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/25"
                          >
                            <RotateCcw className="h-3 w-3" /> Khôi phục
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={toggleExcludeMutation.isPending}
                            onClick={() =>
                              toggleExcludeMutation.mutate({ fbPageId: p.fb_page_id, exclude: true })
                            }
                            title="Loại khỏi danh sách sẵn sàng trong hệ thống (không gỡ khỏi BM thật)"
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
                          >
                            <Ban className="h-3 w-3" /> Loại
                          </button>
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
