import { useMemo, useState } from "react";
import { Ban, ChevronDown, ChevronRight, Layers, Search, Users } from "lucide-react";
import type { BmSystemUser } from "../types";

interface BmSystemUsersPanelProps {
  systemUsers: BmSystemUser[];
}

export function BmSystemUsersPanel({ systemUsers }: BmSystemUsersPanelProps) {
  const [search, setSearch] = useState("");
  const [expandedSuIds, setExpandedSuIds] = useState<string[]>([]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return systemUsers;
    return systemUsers.filter(
      (s) =>
        s.name.toLowerCase().includes(q) ||
        s.fb_system_user_id.toLowerCase().includes(q) ||
        s.role.toLowerCase().includes(q) ||
        s.pages.some(
          (p) =>
            p.name.toLowerCase().includes(q) || p.fb_page_id.toLowerCase().includes(q),
        ),
    );
  }, [systemUsers, search]);

  const toggleExpand = (suId: string) => {
    setExpandedSuIds((prev) =>
      prev.includes(suId) ? prev.filter((x) => x !== suId) : [...prev, suId],
    );
  };

  return (
    <div className="space-y-4">
      {/* Top toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative min-w-[260px] flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tìm tên System User, ID, hoặc tên Page đang sở hữu..."
            className="w-full rounded-xl border border-zinc-800 bg-zinc-900 py-2 pl-8 pr-3 text-xs text-zinc-100 outline-none focus:border-indigo-500"
          />
        </div>
        <div className="text-[11px] text-zinc-400">
          Chế độ chỉ đọc — bấm vào từng Người dùng hệ thống để xem danh sách Fanpage đang sở hữu.
        </div>
      </div>

      {/* System Users List */}
      {filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 p-8 text-center text-sm text-zinc-400">
          Không có Người dùng hệ thống nào. Hãy bấm <strong>Quét lại BM</strong> ở phía trên.
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((su) => {
            const expanded = expandedSuIds.includes(su.fb_system_user_id);

            return (
              <div
                key={su.fb_system_user_id}
                className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50"
              >
                <button
                  type="button"
                  onClick={() => toggleExpand(su.fb_system_user_id)}
                  className="flex w-full flex-wrap items-center justify-between gap-3 px-4 py-3 text-left hover:bg-zinc-900/80"
                >
                  <div className="flex min-w-0 flex-1 items-center gap-3">
                    {expanded ? (
                      <ChevronDown className="h-4 w-4 shrink-0 text-zinc-400" />
                    ) : (
                      <ChevronRight className="h-4 w-4 shrink-0 text-zinc-400" />
                    )}
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Users className="h-4 w-4 text-indigo-400" />
                        <span className="text-sm font-semibold text-white">{su.name}</span>
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                            su.role === "ADMIN"
                              ? "bg-amber-500/20 text-amber-300"
                              : "bg-zinc-800 text-zinc-300"
                          }`}
                        >
                          {su.role}
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                        <span className="font-mono">ID: {su.fb_system_user_id}</span>
                        <span className="inline-flex items-center gap-1 text-emerald-300">
                          <Layers className="h-3 w-3" /> {su.pages_count} Fanpage đang sở hữu
                        </span>
                      </div>
                    </div>
                  </div>
                </button>

                {expanded && (
                  <div className="border-t border-zinc-800/80 bg-zinc-950/60 p-4">
                    <div className="mb-2.5 text-xs font-semibold text-zinc-300">
                      Fanpage đang quản lý ({su.pages_count})
                    </div>

                    {su.pages.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-zinc-800 p-4 text-xs text-zinc-500">
                        System User này chưa được gán Fanpage nào.
                      </div>
                    ) : (
                      <div className="max-h-80 divide-y divide-zinc-800/70 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-900/40">
                        {su.pages.map((p) => (
                          <div
                            key={p.fb_page_id}
                            className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs hover:bg-zinc-900"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <span className="truncate font-medium text-zinc-100">{p.name}</span>
                                {p.is_excluded && (
                                  <span className="inline-flex items-center gap-1 rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] text-rose-300">
                                    <Ban className="h-2.5 w-2.5" /> Đã loại cục bộ
                                  </span>
                                )}
                              </div>
                              <div className="font-mono text-[10px] text-zinc-500">
                                {p.fb_page_id} · {p.ownership_type === "owned" ? "Sở hữu" : "Đối tác"}
                                {p.tasks.length > 0 ? ` · ${p.tasks.join(", ")}` : ""}
                              </div>
                            </div>
                            <span className="shrink-0 rounded bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300">
                              {p.followers_count.toLocaleString("vi-VN")} fl
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
