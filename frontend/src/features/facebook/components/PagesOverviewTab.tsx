import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Lock, Search } from "lucide-react";
import { fetchPagesOverview } from "../api";
import type { TokenGroup } from "../types";

interface PagesOverviewTabProps {
  groups: TokenGroup[];
}

type CoverageFilter = "all" | "complete" | "missing" | "excess_or_duplicate" | "has_locked";

export function PagesOverviewTab({ groups }: PagesOverviewTabProps) {
  const [expectedTokens, setExpectedTokens] = useState(3);
  const [groupId, setGroupId] = useState<string>("");
  const [coverage, setCoverage] = useState<CoverageFilter>("all");
  const [search, setSearch] = useState("");

  const overviewQuery = useQuery({
    queryKey: ["fb-pages-overview", expectedTokens, groupId, coverage, search],
    queryFn: () =>
      fetchPagesOverview({
        expectedTokens,
        groupId: groupId ? Number(groupId) : null,
        coverage,
        search,
      }),
  });

  const data = overviewQuery.data;

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <MetricPill label="Tổng Fanpage duy nhất" value={data?.total_pages ?? 0} tone="neutral" />
        <MetricPill
          label={`Đủ ${expectedTokens} Token/Page`}
          value={data?.complete_count ?? 0}
          tone="green"
        />
        <MetricPill label="Thiếu Token" value={data?.missing_count ?? 0} tone="amber" />
        <MetricPill
          label="Dư / Trùng nhóm"
          value={data?.excess_or_duplicate_count ?? 0}
          tone="red"
        />
        <MetricPill
          label="Page có Token bị khóa"
          value={data?.pages_with_locked_tokens ?? 0}
          tone="red"
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên Page hoặc Page ID..."
              className="w-56 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <select
            value={groupId}
            onChange={(e) => setGroupId(e.target.value)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="">Tất cả nhóm ca</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>

          <select
            value={coverage}
            onChange={(e) => setCoverage(e.target.value as CoverageFilter)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">Tất cả trạng thái độ phủ</option>
            <option value="complete">Đủ mục tiêu</option>
            <option value="missing">Thiếu Token</option>
            <option value="excess_or_duplicate">Dư / Trùng trong nhóm</option>
            <option value="has_locked">Có Token đang bị khóa</option>
          </select>
        </div>

        <label className="flex items-center gap-2 text-xs text-zinc-300">
          <span>Mục tiêu Token / Page:</span>
          <input
            type="number"
            min={1}
            max={20}
            value={expectedTokens}
            onChange={(e) => setExpectedTokens(Math.max(1, Number(e.target.value) || 1))}
            className="w-16 rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1 text-center text-xs font-semibold text-white focus:border-indigo-500 focus:outline-none"
          />
        </label>
      </div>

      <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50">
        {overviewQuery.isLoading ? (
          <div className="p-6 text-sm text-zinc-400">Đang tổng hợp danh sách Fanpage...</div>
        ) : (data?.pages ?? []).length === 0 ? (
          <div className="p-8 text-center text-sm text-zinc-400">
            Chưa có Fanpage nào khớp bộ lọc. Hãy thêm System User Token ở tab &ldquo;Nhóm Ca &amp; Token&rdquo;.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
                  <th className="px-4 py-3 font-medium">Fanpage</th>
                  <th className="px-4 py-3 font-medium">Followers</th>
                  <th className="px-4 py-3 font-medium">Độ phủ Token</th>
                  <th className="px-4 py-3 font-medium">Các Token / Nhóm Ca đang quản lý</th>
                  <th className="px-4 py-3 font-medium">Ghi chú thiếu / trùng</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {(data?.pages ?? []).map((page) => (
                  <tr key={page.id} className="hover:bg-zinc-900/80">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        {page.avatar_url ? (
                          <img
                            src={page.avatar_url}
                            alt=""
                            className="h-8 w-8 rounded-full object-cover"
                          />
                        ) : (
                          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-zinc-800 text-[11px] font-semibold text-zinc-300">
                            {page.name.slice(0, 2).toUpperCase()}
                          </div>
                        )}
                        <div>
                          <div className="font-medium text-zinc-100">{page.name}</div>
                          <div className="font-mono text-[11px] text-zinc-500">
                            {page.fb_page_id}
                            {page.category ? ` · ${page.category}` : ""}
                          </div>
                        </div>
                      </div>
                    </td>

                    <td className="px-4 py-3 text-zinc-300">
                      {page.followers_count.toLocaleString("vi-VN")}
                    </td>

                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          page.coverage_status === "complete"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : page.coverage_status === "missing"
                              ? "bg-amber-500/15 text-amber-300"
                              : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {page.coverage_status === "complete" ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <AlertTriangle className="h-3 w-3" />
                        )}
                        {page.token_count}/{page.expected_token_count} Token
                      </span>
                    </td>

                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1.5">
                        {page.assignments.map((a) => (
                          <span
                            key={a.token_id}
                            className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] ${
                              a.is_locked
                                ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
                                : !a.is_enabled
                                  ? "border-zinc-700 bg-zinc-900 text-zinc-500 line-through"
                                  : "border-zinc-700 bg-zinc-950 text-zinc-200"
                            }`}
                          >
                            {a.group_color && (
                              <span
                                className="h-1.5 w-1.5 rounded-full"
                                style={{ backgroundColor: a.group_color }}
                              />
                            )}
                            <span>
                              {a.group_name ? `${a.group_name} · ` : ""}
                              {a.token_name}
                            </span>
                            {a.is_locked && <Lock className="h-3 w-3 text-rose-400" />}
                          </span>
                        ))}
                      </div>
                    </td>

                    <td className="px-4 py-3 text-[11px]">
                      {page.duplicate_group_names.length > 0 && (
                        <div className="text-rose-300">
                          Trùng trong nhóm: {page.duplicate_group_names.join(", ")}
                        </div>
                      )}
                      {page.missing_group_names.length > 0 && (
                        <div className="text-amber-300">
                          Thiếu ca: {page.missing_group_names.join(", ")}
                        </div>
                      )}
                      {page.duplicate_group_names.length === 0 &&
                        page.missing_group_names.length === 0 && (
                          <span className="text-emerald-400/90">Đủ nhóm ca</span>
                        )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function MetricPill({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone: "neutral" | "green" | "amber" | "red";
}) {
  const valueClass =
    tone === "green"
      ? "text-emerald-300"
      : tone === "amber"
        ? "text-amber-300"
        : tone === "red"
          ? "text-rose-300"
          : "text-white";

  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5">
      <div className="text-[11px] font-medium text-zinc-400">{label}</div>
      <div className={`mt-1 text-2xl font-semibold ${valueClass}`}>{value}</div>
    </div>
  );
}
