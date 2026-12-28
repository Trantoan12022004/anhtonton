import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Calendar,
  Check,
  Copy,
  ExternalLink,
  Film,
  Loader2,
  Play,
  RefreshCw,
  Search,
  User,
} from "lucide-react";
import { fetchAdminAutoReelsLogs } from "../api/adminApi";
import type { AdminCredentials, AutoReelsLogEntry } from "../types";
import { ReelsPreviewModal } from "./ReelsPreviewModal";

interface AutoReelsLogsViewProps {
  creds: AdminCredentials;
  onBanner: (tone: "ok" | "error", text: string) => void;
}

async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function getUserKey(item: AutoReelsLogEntry): string {
  return item.machine_id || item.user_name || "unknown";
}

function getUserLabel(item: AutoReelsLogEntry): string {
  if (item.user_name) {
    return item.contact ? `${item.user_name} (${item.contact})` : item.user_name;
  }
  return item.device_name || item.machine_id || "Chưa định danh";
}

export function AutoReelsLogsView({ creds, onBanner }: AutoReelsLogsViewProps) {
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [availableDates, setAvailableDates] = useState<string[]>([]);
  const [items, setItems] = useState<AutoReelsLogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [selectedUserKey, setSelectedUserKey] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [uniqueOnly, setUniqueOnly] = useState(false);
  const [checkedRowIds, setCheckedRowIds] = useState<string[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [previewRowId, setPreviewRowId] = useState<string | null>(null);

  const loadLogs = useCallback(
    async (dateParam?: string) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const res = await fetchAdminAutoReelsLogs(creds, dateParam);
        setAvailableDates(res.available_dates || []);
        setSelectedDate(res.selected_date || "all");
        setItems(res.items || []);
        setCheckedRowIds([]);
      } catch (err) {
        const msg =
          err instanceof Error
            ? err.message
            : "Không thể tải danh sách nguồn Reels từ Google Sheets.";
        setErrorMsg(msg);
      } finally {
        setLoading(false);
      }
    },
    [creds],
  );

  useEffect(() => {
    void loadLogs("");
  }, [loadLogs]);

  // Reset user filter if chosen user doesn't exist on newly selected date
  const userSummaries = useMemo(() => {
    const map = new Map<
      string,
      {
        key: string;
        label: string;
        userName: string;
        contact: string;
        machineId: string;
        count: number;
        uniqueUrls: Set<string>;
      }
    >();
    for (const it of items) {
      const key = getUserKey(it);
      let entry = map.get(key);
      if (!entry) {
        entry = {
          key,
          label: getUserLabel(it),
          userName: it.user_name,
          contact: it.contact,
          machineId: it.machine_id,
          count: 0,
          uniqueUrls: new Set<string>(),
        };
        map.set(key, entry);
      }
      entry.count += 1;
      entry.uniqueUrls.add(it.reels_url);
    }
    return Array.from(map.values()).sort((a, b) => b.count - a.count);
  }, [items]);

  useEffect(() => {
    if (
      selectedUserKey !== "all" &&
      !userSummaries.some((u) => u.key === selectedUserKey)
    ) {
      setSelectedUserKey("all");
    }
  }, [userSummaries, selectedUserKey]);

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    const seenUrls = new Set<string>();
    const out: AutoReelsLogEntry[] = [];
    for (const it of items) {
      if (selectedUserKey !== "all" && getUserKey(it) !== selectedUserKey) {
        continue;
      }
      if (q) {
        const hay = [
          it.reels_url,
          it.user_name,
          it.contact,
          it.machine_id,
          it.device_name,
          it.job_id,
          it.date_vn,
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) continue;
      }
      if (uniqueOnly) {
        if (seenUrls.has(it.reels_url)) continue;
        seenUrls.add(it.reels_url);
      }
      out.push(it);
    }
    return out;
  }, [items, selectedUserKey, search, uniqueOnly]);

  const checkedSet = useMemo(() => new Set(checkedRowIds), [checkedRowIds]);
  const selectedRows = useMemo(
    () => filteredItems.filter((it) => checkedSet.has(it.row_id)),
    [filteredItems, checkedSet],
  );
  const selectedUniqueUrls = useMemo(
    () => Array.from(new Set(selectedRows.map((r) => r.reels_url))),
    [selectedRows],
  );

  const allVisibleChecked =
    filteredItems.length > 0 &&
    filteredItems.every((it) => checkedSet.has(it.row_id));

  const toggleRow = (rowId: string) => {
    setCheckedRowIds((prev) =>
      prev.includes(rowId) ? prev.filter((id) => id !== rowId) : [...prev, rowId],
    );
  };

  const toggleAllVisible = () => {
    if (allVisibleChecked) {
      const visSet = new Set(filteredItems.map((it) => it.row_id));
      setCheckedRowIds((prev) => prev.filter((id) => !visSet.has(id)));
    } else {
      setCheckedRowIds((prev) =>
        Array.from(new Set([...prev, ...filteredItems.map((it) => it.row_id)])),
      );
    }
  };

  const handleCopyUrls = async (urls: string[], label: string) => {
    if (urls.length === 0) return;
    const ok = await copyTextToClipboard(urls.join("\n"));
    if (ok) {
      onBanner("ok", `Đã copy ${urls.length} link Reels (${label}) vào bộ nhớ tạm!`);
    } else {
      onBanner("error", "Không thể truy cập bộ nhớ tạm của trình duyệt.");
    }
  };

  const handleCopySingle = async (row: AutoReelsLogEntry) => {
    const ok = await copyTextToClipboard(row.reels_url);
    if (ok) {
      setCopiedId(row.row_id);
      setTimeout(() => setCopiedId((cur) => (cur === row.row_id ? null : cur)), 1800);
    }
  };

  const handleChangeDate = (nextDate: string) => {
    setSelectedDate(nextDate);
    setSelectedUserKey("all");
    setCheckedRowIds([]);
    void loadLogs(nextDate);
  };

  const totalUniqueInView = useMemo(
    () => new Set(filteredItems.map((it) => it.reels_url)).size,
    [filteredItems],
  );

  const previewIndex = useMemo(
    () => (previewRowId ? filteredItems.findIndex((it) => it.row_id === previewRowId) : -1),
    [filteredItems, previewRowId],
  );

  return (
    <div className="space-y-4">
      {/* Top Filters: Date + User + Search + Refresh */}
      <div className="space-y-3 rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs">
              <Calendar className="h-3.5 w-3.5 text-indigo-400" />
              <span className="text-zinc-400">Ngày:</span>
              <select
                value={selectedDate || "all"}
                onChange={(e) => handleChangeDate(e.target.value)}
                disabled={loading}
                className="bg-zinc-950 font-medium text-white focus:outline-none"
              >
                {availableDates.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
                <option value="all">Tất cả các ngày (gần nhất)</option>
              </select>
            </div>

            <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs">
              <User className="h-3.5 w-3.5 text-emerald-400" />
              <span className="text-zinc-400">User:</span>
              <select
                value={selectedUserKey}
                onChange={(e) => {
                  setSelectedUserKey(e.target.value);
                  setCheckedRowIds([]);
                }}
                className="max-w-[220px] bg-zinc-950 font-medium text-white focus:outline-none"
              >
                <option value="all">Tất cả User ({userSummaries.length})</option>
                {userSummaries.map((u) => (
                  <option key={u.key} value={u.key}>
                    {u.label} ({u.count} link)
                  </option>
                ))}
              </select>
            </div>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Tìm link Reels, user, mã máy..."
                className="w-60 rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950/80 px-2.5 py-1.5 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={uniqueOnly}
                onChange={(e) => setUniqueOnly(e.target.checked)}
                className="accent-indigo-500"
              />
              <span>Ẩn link trùng</span>
            </label>
          </div>

          <div className="flex items-center gap-2">
            {filteredItems.length > 0 && (
              <button
                type="button"
                onClick={() =>
                  void handleCopyUrls(
                    Array.from(new Set(filteredItems.map((it) => it.reels_url))),
                    `toàn bộ bộ lọc ${selectedDate === "all" ? "tất cả ngày" : selectedDate}`,
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25"
              >
                <Copy className="h-3.5 w-3.5" />
                Copy tất cả ({totalUniqueInView} link)
              </button>
            )}
            <button
              type="button"
              onClick={() => void loadLogs(selectedDate)}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Tải lại
            </button>
          </div>
        </div>

        {/* Quick Date Pills (recent 7 days) */}
        {availableDates.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-zinc-800/80 pt-2.5">
            <span className="mr-1 text-[11px] text-zinc-500">Chọn nhanh ngày:</span>
            {availableDates.slice(0, 10).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => handleChangeDate(d)}
                className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                  selectedDate === d
                    ? "bg-indigo-600 text-white"
                    : "bg-zinc-950 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                }`}
              >
                {d}
              </button>
            ))}
            <button
              type="button"
              onClick={() => handleChangeDate("all")}
              className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                selectedDate === "all"
                  ? "bg-indigo-600 text-white"
                  : "bg-zinc-950 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
              }`}
            >
              Tất cả ngày
            </button>
          </div>
        )}

        {/* Per-User Quick Breakdown Pills */}
        {userSummaries.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-zinc-800/80 pt-2.5">
            <span className="mr-1 text-[11px] text-zinc-500">Theo User:</span>
            <button
              type="button"
              onClick={() => {
                setSelectedUserKey("all");
                setCheckedRowIds([]);
              }}
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                selectedUserKey === "all"
                  ? "bg-emerald-600 text-white"
                  : "bg-zinc-950 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
              }`}
            >
              Tất cả ({items.length})
            </button>
            {userSummaries.map((u) => (
              <button
                key={u.key}
                type="button"
                onClick={() => {
                  setSelectedUserKey(u.key);
                  setCheckedRowIds([]);
                }}
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                  selectedUserKey === u.key
                    ? "bg-emerald-600 text-white"
                    : "bg-zinc-950 text-zinc-300 hover:bg-zinc-800"
                }`}
                title={`Máy: ${u.machineId} · ${u.uniqueUrls.size} link duy nhất`}
              >
                {u.userName || u.machineId} · {u.count}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Multi-Select Floating Action Bar */}
      {selectedRows.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs">
          <div className="text-emerald-100">
            Đã chọn <strong className="text-white">{selectedRows.length}</strong> dòng (
            <strong className="text-emerald-300">{selectedUniqueUrls.length}</strong> link duy nhất)
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() =>
                void handleCopyUrls(
                  selectedRows.map((r) => r.reels_url),
                  "các dòng đã chọn",
                )
              }
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              <Copy className="h-3.5 w-3.5" />
              Copy {selectedRows.length} link đã chọn
            </button>
            {selectedUniqueUrls.length < selectedRows.length && (
              <button
                type="button"
                onClick={() =>
                  void handleCopyUrls(selectedUniqueUrls, "link duy nhất đã chọn")
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/40 bg-emerald-500/20 px-3 py-1.5 text-xs font-medium text-emerald-100 hover:bg-emerald-500/30"
              >
                <Copy className="h-3.5 w-3.5" />
                Copy {selectedUniqueUrls.length} link duy nhất
              </button>
            )}
            <button
              type="button"
              onClick={() => setCheckedRowIds([])}
              className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Bỏ chọn
            </button>
          </div>
        </div>
      )}

      {errorMsg && (
        <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
          <strong>Lỗi tải nguồn Reels:</strong> {errorMsg}
          <div className="mt-1 text-[11px] text-rose-300/90">
            Nếu thông báo <em>&ldquo;Action POST không hợp lệ: admin_autoreels_logs&rdquo;</em>, bạn hãy cập nhật Google Apps Script mới nhất và bấm <strong>Deploy → Manage deployments → Edit → New version → Deploy</strong>.
          </div>
        </div>
      )}

      {/* Results Table */}
      <div className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50">
        {loading ? (
          <div className="flex items-center justify-center py-12 text-xs text-zinc-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải danh sách link Reels từ Google Sheets...
          </div>
        ) : filteredItems.length === 0 ? (
          <div className="p-10 text-center text-xs text-zinc-400">
            <Film className="mx-auto mb-2 h-8 w-8 text-zinc-600" />
            Chưa có link Reels nào trong ngày/bộ lọc đang chọn.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/70 text-[11px] text-zinc-400">
                  <th className="w-10 px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      checked={allVisibleChecked}
                      onChange={toggleAllVisible}
                      title="Chọn tất cả dòng đang hiển thị"
                      className="h-4 w-4 accent-emerald-500"
                    />
                  </th>
                  <th className="px-3 py-3 font-medium">Thời gian (VN)</th>
                  <th className="px-3 py-3 font-medium">Người dùng / Máy</th>
                  <th className="px-3 py-3 font-medium">Link nguồn Reels</th>
                  <th className="px-3 py-3 font-medium">Chế độ</th>
                  <th className="px-3 py-3 text-right font-medium">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {filteredItems.map((row) => {
                  const isChecked = checkedSet.has(row.row_id);
                  const isCopied = copiedId === row.row_id;
                  return (
                    <tr
                      key={row.row_id}
                      className={
                        isChecked
                          ? "bg-emerald-500/10 hover:bg-emerald-500/15"
                          : "hover:bg-zinc-900/80"
                      }
                    >
                      <td className="px-3 py-2.5 text-center">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={() => toggleRow(row.row_id)}
                          className="h-4 w-4 accent-emerald-500"
                        />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-zinc-300">
                        <div>{row.timestamp_vn || row.date_vn}</div>
                        {row.app_version && (
                          <div className="text-[10px] text-zinc-500">v{row.app_version}</div>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="font-medium text-white">
                          {row.user_name || row.device_name || "—"}
                        </div>
                        <div className="font-mono text-[10px] text-zinc-500">
                          {row.machine_id}
                          {row.contact ? ` · ${row.contact}` : ""}
                        </div>
                      </td>
                      <td className="max-w-md px-3 py-2.5">
                        <button
                          type="button"
                          onClick={() => setPreviewRowId(row.row_id)}
                          className="block max-w-full truncate text-left font-mono text-[11px] text-sky-400 hover:text-sky-300 hover:underline"
                          title={`Bấm để xem Preview Popup: ${row.reels_url}`}
                        >
                          {row.reels_url}
                        </button>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5">
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-medium ${
                            row.pipeline_mode === "caption_only_wait_video"
                              ? "bg-amber-500/15 text-amber-300"
                              : "bg-indigo-500/15 text-indigo-300"
                          }`}
                        >
                          {row.pipeline_mode === "caption_only_wait_video"
                            ? "Kiểu 2 (Caption)"
                            : "Kiểu 1 (Full Auto)"}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => setPreviewRowId(row.row_id)}
                            title="Xem trước Reels trong popup ngay trên trang"
                            className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/45 bg-indigo-500/20 px-2.5 py-1 text-[11px] font-medium text-indigo-200 transition hover:bg-indigo-500/35"
                          >
                            <Play className="h-3 w-3 fill-current" />
                            Preview
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleCopySingle(row)}
                            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] transition ${
                              isCopied
                                ? "border-emerald-500/50 bg-emerald-500/20 text-emerald-200"
                                : "border-zinc-700 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
                            }`}
                          >
                            {isCopied ? (
                              <>
                                <Check className="h-3 w-3" /> Đã copy
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" /> Copy
                              </>
                            )}
                          </button>
                          <a
                            href={row.reels_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title="Mở link ở tab mới"
                            className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25"
                          >
                            <ExternalLink className="h-3 w-3" />
                            Mở link
                          </a>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {previewIndex >= 0 && (
        <ReelsPreviewModal
          items={filteredItems}
          currentIndex={previewIndex}
          isCurrentChecked={checkedSet.has(filteredItems[previewIndex].row_id)}
          onChangeIndex={(nextIdx) => {
            const target = filteredItems[nextIdx];
            if (target) setPreviewRowId(target.row_id);
          }}
          onToggleCheck={toggleRow}
          onCopyUrl={(row) => void handleCopySingle(row)}
          onClose={() => setPreviewRowId(null)}
        />
      )}
    </div>
  );
}
