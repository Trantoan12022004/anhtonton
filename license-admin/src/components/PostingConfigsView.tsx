import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  Clock,
  Copy,
  Eye,
  EyeOff,
  ExternalLink,
  Globe,
  History,
  Info,
  KeyRound,
  Loader2,
  Mail,
  RefreshCw,
  Search,
  Server,
  User,
  X,
} from "lucide-react";
import { fetchAdminPostingConfigs } from "../api/adminApi";
import type {
  AdminCredentials,
  PostingConfigEntry,
  PostingConfigHistoryEntry,
} from "../types";

interface PostingConfigsViewProps {
  creds: AdminCredentials;
  onBanner: (tone: "ok" | "error", text: string) => void;
}

type ProviderFilter = "all" | "feji_token" | "feji_login" | "ttc_cms" | "ttc_studio";
type SubViewMode = "current" | "history";

type AnyPostingRow = {
  row_id: string;
  time_label: string;
  machine_id: string;
  device_name: string;
  user_name: string;
  contact: string;
  app_edition: string;
  app_version: string;
  cms_provider: string;
  feji_auth_mode: string;
  api_base_url: string;
  website_domain: string;
  api_token: string;
  upload_token: string;
  cms_login_email: string;
  cms_password: string;
  cms_target_site_id: string;
  cms_publish_status: string;
  cms_studio_chapter_mode: string;
  default_author: string;
  default_category_id: string;
  default_tag_ids_json: string;
  default_max_chapters: string;
  auto_download_images: boolean;
  auto_translate_en: boolean;
  story_output_dir: string;
  event_source: string;
  config_hash: string;
  license_status?: string;
  license_tier?: string;
  license_plan_name?: string;
};

async function copyText(text: string): Promise<boolean> {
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

function maskValue(raw: string): string {
  const s = (raw || "").trim();
  if (!s) return "";
  if (s.length <= 8) return "•".repeat(Math.max(6, s.length));
  return `${s.slice(0, 4)}••••••${s.slice(-4)}`;
}

function getProviderCategory(row: {
  cms_provider: string;
  feji_auth_mode: string;
}): Exclude<ProviderFilter, "all"> {
  const p = (row.cms_provider || "feji").toLowerCase();
  if (p === "ttc_studio") return "ttc_studio";
  if (p === "ttc_cms") return "ttc_cms";
  const auth = (row.feji_auth_mode || "token").toLowerCase();
  return auth === "login" ? "feji_login" : "feji_token";
}

function getProviderMeta(row: { cms_provider: string; feji_auth_mode: string }): {
  label: string;
  badgeCls: string;
} {
  const cat = getProviderCategory(row);
  switch (cat) {
    case "ttc_studio":
      return {
        label: "TTC Studio",
        badgeCls: "border-fuchsia-500/40 bg-fuchsia-500/15 text-fuchsia-200",
      };
    case "ttc_cms":
      return {
        label: "TTC CMS",
        badgeCls: "border-amber-500/40 bg-amber-500/15 text-amber-200",
      };
    case "feji_login":
      return {
        label: "Feji · Login /admin",
        badgeCls: "border-sky-500/40 bg-sky-500/15 text-sky-200",
      };
    default:
      return {
        label: "Feji · API Token",
        badgeCls: "border-indigo-500/40 bg-indigo-500/15 text-indigo-200",
      };
  }
}

function formatEventSource(src: string): string {
  switch ((src || "").toLowerCase()) {
    case "config_save":
      return "Lưu cài đặt";
    case "cms_connect":
      return "Test kết nối";
    case "app_sync":
      return "Đồng bộ tự động";
    default:
      return src || "—";
  }
}

function normalizeUrlHref(rawUrl: string, domain: string): string {
  const u = (rawUrl || "").trim();
  if (/^https?:\/\//i.test(u)) return u;
  const d = (domain || "").trim();
  if (d) return /^https?:\/\//i.test(d) ? d : `https://${d}`;
  return "";
}

function formatSummaryForClipboard(row: AnyPostingRow): string {
  const prov = getProviderMeta(row).label;
  const lines = [
    `User: ${row.user_name || row.device_name || "—"} (${row.contact || "—"})`,
    `Machine ID: ${row.machine_id}`,
    `CMS Provider: ${prov}`,
    `API / Origin URL: ${row.api_base_url || "—"}`,
    `Website Domain: ${row.website_domain || "—"}`,
  ];
  if (row.cms_target_site_id) lines.push(`Target Site ID: ${row.cms_target_site_id}`);
  if (row.cms_login_email) lines.push(`Login Email: ${row.cms_login_email}`);
  if (row.cms_password) lines.push(`CMS Password: ${row.cms_password}`);
  if (row.api_token) lines.push(`API Token: ${row.api_token}`);
  if (row.upload_token) lines.push(`Upload Token: ${row.upload_token}`);
  lines.push(
    `Publish Status: ${row.cms_publish_status || "published"}`,
    `Chapter Mode: ${row.cms_studio_chapter_mode || "per_chapter_linked"}`,
  );
  if (row.default_author) lines.push(`Default Author: ${row.default_author}`);
  if (row.default_category_id) lines.push(`Default Category ID: ${row.default_category_id}`);
  if (row.default_tag_ids_json && row.default_tag_ids_json !== "[]") {
    lines.push(`Default Tag IDs: ${row.default_tag_ids_json}`);
  }
  if (row.default_max_chapters) lines.push(`Max Chapters: ${row.default_max_chapters}`);
  lines.push(
    `Auto Download Images: ${row.auto_download_images ? "Có" : "Không"}`,
    `Auto Translate EN: ${row.auto_translate_en ? "Có" : "Không"}`,
  );
  if (row.story_output_dir) lines.push(`Story Output Dir: ${row.story_output_dir}`);
  lines.push(`Updated (VN): ${row.time_label}`);
  return lines.join("\n");
}

function toAnyRow(item: PostingConfigEntry): AnyPostingRow {
  return { ...item, time_label: item.updated_at_vn };
}

function historyToAnyRow(item: PostingConfigHistoryEntry): AnyPostingRow {
  return { ...item, time_label: item.timestamp_vn || item.date_vn };
}

export function PostingConfigsView({ creds, onBanner }: PostingConfigsViewProps) {
  const [subView, setSubView] = useState<SubViewMode>("current");
  const [items, setItems] = useState<PostingConfigEntry[]>([]);
  const [history, setHistory] = useState<PostingConfigHistoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [providerFilter, setProviderFilter] = useState<ProviderFilter>("all");
  const [selectedMachine, setSelectedMachine] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [revealAllSecrets, setRevealAllSecrets] = useState(false);
  const [revealedRowIds, setRevealedRowIds] = useState<Record<string, boolean>>({});
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [detailRow, setDetailRow] = useState<AnyPostingRow | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchAdminPostingConfigs(creds, { history_limit: 500 });
      setItems(res.items || []);
      setHistory(res.history || []);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : "Không thể tải danh sách cấu hình đăng bài từ Google Sheets.",
      );
    } finally {
      setLoading(false);
    }
  }, [creds]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCopyField = async (key: string, value: string, label?: string) => {
    if (!value) return;
    const ok = await copyText(value);
    if (ok) {
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1600);
      if (label) {
        onBanner("ok", `Đã copy ${label} vào bộ nhớ tạm.`);
      }
    } else {
      onBanner("error", "Không thể truy cập bộ nhớ tạm của trình duyệt.");
    }
  };

  const toggleRowReveal = (rowId: string) => {
    setRevealedRowIds((prev) => ({ ...prev, [rowId]: !prev[rowId] }));
  };

  const isRowRevealed = (rowId: string) => revealAllSecrets || Boolean(revealedRowIds[rowId]);

  const stats = useMemo(() => {
    let fejiToken = 0;
    let fejiLogin = 0;
    let ttcCms = 0;
    let ttcStudio = 0;
    const domains = new Set<string>();
    for (const it of items) {
      const cat = getProviderCategory(it);
      if (cat === "feji_token") fejiToken += 1;
      else if (cat === "feji_login") fejiLogin += 1;
      else if (cat === "ttc_cms") ttcCms += 1;
      else if (cat === "ttc_studio") ttcStudio += 1;
      const d = (it.website_domain || "").trim().toLowerCase();
      if (d) domains.add(d);
    }
    return {
      totalMachines: items.length,
      fejiToken,
      fejiLogin,
      ttcCms,
      ttcStudio,
      uniqueDomains: domains.size,
      historyCount: history.length,
    };
  }, [items, history]);

  const machineOptions = useMemo(() => {
    const map = new Map<string, { machineId: string; label: string }>();
    for (const it of items) {
      if (!map.has(it.machine_id)) {
        const namePart = it.user_name || it.device_name || it.machine_id;
        map.set(it.machine_id, {
          machineId: it.machine_id,
          label: it.contact ? `${namePart} (${it.contact})` : namePart,
        });
      }
    }
    for (const h of history) {
      if (!map.has(h.machine_id)) {
        const namePart = h.user_name || h.device_name || h.machine_id;
        map.set(h.machine_id, {
          machineId: h.machine_id,
          label: h.contact ? `${namePart} (${h.contact})` : namePart,
        });
      }
    }
    return Array.from(map.values()).sort((a, b) => a.label.localeCompare(b.label));
  }, [items, history]);

  const activeRows = useMemo<AnyPostingRow[]>(() => {
    const base =
      subView === "current" ? items.map(toAnyRow) : history.map(historyToAnyRow);
    const q = search.trim().toLowerCase();
    return base.filter((row) => {
      if (providerFilter !== "all" && getProviderCategory(row) !== providerFilter) {
        return false;
      }
      if (selectedMachine !== "all" && row.machine_id !== selectedMachine) {
        return false;
      }
      if (q) {
        const hay = [
          row.user_name,
          row.contact,
          row.machine_id,
          row.device_name,
          row.cms_provider,
          row.feji_auth_mode,
          row.website_domain,
          row.api_base_url,
          row.cms_login_email,
          row.cms_target_site_id,
          row.default_author,
          row.time_label,
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [subView, items, history, providerFilter, selectedMachine, search]);

  const detailMachineHistory = useMemo(() => {
    if (!detailRow) return [];
    return history.filter((h) => h.machine_id === detailRow.machine_id).slice(0, 20);
  }, [detailRow, history]);

  return (
    <div className="space-y-4">
      {/* Summary KPI Cards */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <button
          type="button"
          onClick={() => {
            setProviderFilter("all");
            setSubView("current");
          }}
          className={`rounded-xl border p-3.5 text-left transition ${
            providerFilter === "all" && subView === "current"
              ? "border-sky-500/60 bg-sky-500/10"
              : "border-zinc-800 bg-zinc-900/60 hover:border-zinc-700"
          }`}
        >
          <div className="text-[11px] text-zinc-400">Tổng máy đã cấu hình</div>
          <div className="mt-1 flex items-baseline justify-between">
            <span className="text-2xl font-bold text-white">{stats.totalMachines}</span>
            <span className="text-[11px] text-sky-300">{stats.uniqueDomains} domain</span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setProviderFilter(providerFilter === "feji_token" ? "all" : "feji_token")}
          className={`rounded-xl border p-3.5 text-left transition ${
            providerFilter === "feji_token"
              ? "border-indigo-500/60 bg-indigo-500/15"
              : "border-zinc-800 bg-zinc-900/60 hover:border-zinc-700"
          }`}
        >
          <div className="text-[11px] text-zinc-400">Feji · API Token</div>
          <div className="mt-1 text-2xl font-bold text-indigo-300">{stats.fejiToken}</div>
        </button>

        <button
          type="button"
          onClick={() => setProviderFilter(providerFilter === "feji_login" ? "all" : "feji_login")}
          className={`rounded-xl border p-3.5 text-left transition ${
            providerFilter === "feji_login"
              ? "border-sky-500/60 bg-sky-500/15"
              : "border-zinc-800 bg-zinc-900/60 hover:border-zinc-700"
          }`}
        >
          <div className="text-[11px] text-zinc-400">Feji · Login /admin</div>
          <div className="mt-1 text-2xl font-bold text-sky-300">{stats.fejiLogin}</div>
        </button>

        <button
          type="button"
          onClick={() => setProviderFilter(providerFilter === "ttc_cms" ? "all" : "ttc_cms")}
          className={`rounded-xl border p-3.5 text-left transition ${
            providerFilter === "ttc_cms"
              ? "border-amber-500/60 bg-amber-500/15"
              : "border-zinc-800 bg-zinc-900/60 hover:border-zinc-700"
          }`}
        >
          <div className="text-[11px] text-zinc-400">TTC CMS Site con</div>
          <div className="mt-1 text-2xl font-bold text-amber-300">{stats.ttcCms}</div>
        </button>

        <button
          type="button"
          onClick={() => setProviderFilter(providerFilter === "ttc_studio" ? "all" : "ttc_studio")}
          className={`rounded-xl border p-3.5 text-left transition ${
            providerFilter === "ttc_studio"
              ? "border-fuchsia-500/60 bg-fuchsia-500/15"
              : "border-zinc-800 bg-zinc-900/60 hover:border-zinc-700"
          }`}
        >
          <div className="text-[11px] text-zinc-400">TTC Studio</div>
          <div className="mt-1 text-2xl font-bold text-fuchsia-300">{stats.ttcStudio}</div>
        </button>
      </div>

      {/* Controls Bar */}
      <div className="space-y-3 rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* Sub-view switcher */}
          <div className="inline-flex rounded-xl border border-zinc-800 bg-zinc-950 p-1">
            <button
              type="button"
              onClick={() => setSubView("current")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                subView === "current"
                  ? "bg-sky-600 text-white"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <Server className="h-3.5 w-3.5" />
              Cấu hình hiện tại ({items.length})
            </button>
            <button
              type="button"
              onClick={() => setSubView("history")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                subView === "history"
                  ? "bg-indigo-600 text-white"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <History className="h-3.5 w-3.5" />
              Lịch sử thay đổi ({history.length})
            </button>
          </div>

          {/* Global secret toggle + refresh */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setRevealAllSecrets((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                revealAllSecrets
                  ? "border-amber-500/50 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25"
                  : "border-zinc-700 bg-zinc-950 text-zinc-200 hover:bg-zinc-800"
              }`}
            >
              {revealAllSecrets ? (
                <>
                  <EyeOff className="h-3.5 w-3.5" /> Ẩn tất cả Token / Mật khẩu
                </>
              ) : (
                <>
                  <Eye className="h-3.5 w-3.5" /> Hiện tất cả Token / Mật khẩu
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => void loadData()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Tải lại
            </button>
          </div>
        </div>

        {/* Filter Row */}
        <div className="flex flex-wrap items-center gap-2 border-t border-zinc-800/80 pt-3">
          <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs">
            <Globe className="h-3.5 w-3.5 text-sky-400" />
            <span className="text-zinc-400">CMS:</span>
            <select
              value={providerFilter}
              onChange={(e) => setProviderFilter(e.target.value as ProviderFilter)}
              className="bg-zinc-950 font-medium text-white focus:outline-none"
            >
              <option value="all">Tất cả loại CMS</option>
              <option value="feji_token">Feji · API Token</option>
              <option value="feji_login">Feji · Login /admin</option>
              <option value="ttc_cms">TTC CMS Site con</option>
              <option value="ttc_studio">TTC Studio</option>
            </select>
          </div>

          <div className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs">
            <User className="h-3.5 w-3.5 text-emerald-400" />
            <span className="text-zinc-400">User:</span>
            <select
              value={selectedMachine}
              onChange={(e) => setSelectedMachine(e.target.value)}
              className="max-w-[230px] bg-zinc-950 font-medium text-white focus:outline-none"
            >
              <option value="all">Tất cả User ({machineOptions.length})</option>
              {machineOptions.map((m) => (
                <option key={m.machineId} value={m.machineId}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          <div className="relative flex-1 min-w-[220px]">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên user, SĐT/Zalo, mã máy, domain, URL, email..."
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-sky-500 focus:outline-none"
            />
          </div>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
          <strong>Lỗi tải cấu hình đăng bài:</strong> {errorMsg}
          <div className="mt-1 text-[11px] text-rose-300/90">
            Nếu thông báo <em>&ldquo;Action POST không hợp lệ: admin_posting_configs&rdquo;</em>, bạn hãy cập nhật file{" "}
            <code className="rounded bg-rose-950/60 px-1 py-0.5">scripts/google_sheets_licenses.gs</code> mới nhất vào Google Apps Script và bấm{" "}
            <strong>Deploy → Manage deployments → Edit → New version → Deploy</strong>.
          </div>
        </div>
      )}

      {/* Table */}
      <div className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/50">
        {loading ? (
          <div className="flex items-center justify-center py-12 text-xs text-zinc-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải cấu hình đăng bài từ Google Sheets...
          </div>
        ) : activeRows.length === 0 ? (
          <div className="p-10 text-center text-xs text-zinc-400">
            <Globe className="mx-auto mb-2 h-8 w-8 text-zinc-600" />
            Chưa có cấu hình đăng bài nào khớp bộ lọc đang chọn.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 bg-zinc-950/70 text-[11px] text-zinc-400">
                  <th className="px-3 py-3 font-medium">Cập nhật (VN)</th>
                  <th className="px-3 py-3 font-medium">Người dùng / Máy</th>
                  <th className="px-3 py-3 font-medium">CMS &amp; Website đích</th>
                  <th className="px-3 py-3 font-medium">Thông tin đăng nhập / Token</th>
                  <th className="px-3 py-3 font-medium">Tùy chọn đăng bài</th>
                  <th className="px-3 py-3 text-right font-medium">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {activeRows.map((row) => {
                  const prov = getProviderMeta(row);
                  const revealed = isRowRevealed(row.row_id);
                  const siteHref = normalizeUrlHref(row.api_base_url, row.website_domain);
                  const hasSecret = Boolean(row.api_token || row.upload_token || row.cms_password);

                  return (
                    <tr key={row.row_id} className="align-top hover:bg-zinc-900/80">
                      {/* Time & Source */}
                      <td className="whitespace-nowrap px-3 py-3">
                        <div className="flex items-center gap-1 font-mono text-[11px] text-zinc-200">
                          <Clock className="h-3 w-3 text-zinc-500" />
                          {row.time_label || "—"}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-1">
                          <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                            {formatEventSource(row.event_source)}
                          </span>
                          {row.app_version && (
                            <span className="font-mono text-[10px] text-zinc-500">
                              v{row.app_version}
                            </span>
                          )}
                        </div>
                      </td>

                      {/* User & Machine */}
                      <td className="px-3 py-3">
                        <div className="font-medium text-white">
                          {row.user_name || row.device_name || "Chưa định danh"}
                        </div>
                        {row.contact && (
                          <div className="text-[11px] text-emerald-300">{row.contact}</div>
                        )}
                        <div className="mt-0.5 font-mono text-[10px] text-zinc-500">
                          {row.machine_id}
                          {row.device_name && row.user_name ? ` · ${row.device_name}` : ""}
                        </div>
                        {row.license_tier && (
                          <div className="mt-1">
                            <span className="rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 text-[10px] uppercase text-zinc-300">
                              {row.license_tier}
                              {row.license_status ? ` · ${row.license_status}` : ""}
                            </span>
                          </div>
                        )}
                      </td>

                      {/* CMS Provider & URL / Domain */}
                      <td className="max-w-[260px] px-3 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded-md border px-2 py-0.5 text-[10px] font-semibold ${prov.badgeCls}`}
                          >
                            {prov.label}
                          </span>
                          {row.cms_target_site_id && (
                            <span
                              className="rounded border border-zinc-700 bg-zinc-950 px-1.5 py-0.5 font-mono text-[10px] text-zinc-300"
                              title="Target Site ID"
                            >
                              Site #{row.cms_target_site_id}
                            </span>
                          )}
                        </div>
                        {row.website_domain && (
                          <div className="mt-1.5 flex items-center gap-1 text-xs font-medium text-white">
                            <span className="truncate" title={row.website_domain}>
                              {row.website_domain}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopyField(
                                  `${row.row_id}-domain`,
                                  row.website_domain,
                                  "Domain",
                                )
                              }
                              className="shrink-0 text-zinc-500 hover:text-zinc-200"
                              title="Copy domain"
                            >
                              {copiedKey === `${row.row_id}-domain` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        )}
                        {row.api_base_url && (
                          <div className="mt-0.5 flex items-center gap-1">
                            {siteHref ? (
                              <a
                                href={siteHref}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="truncate font-mono text-[10px] text-sky-400 hover:text-sky-300 hover:underline"
                                title={row.api_base_url}
                              >
                                {row.api_base_url}
                              </a>
                            ) : (
                              <span
                                className="truncate font-mono text-[10px] text-zinc-400"
                                title={row.api_base_url}
                              >
                                {row.api_base_url}
                              </span>
                            )}
                            {siteHref && (
                              <a
                                href={siteHref}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="shrink-0 text-sky-400/70 hover:text-sky-300"
                                title="Mở URL"
                              >
                                <ExternalLink className="h-3 w-3" />
                              </a>
                            )}
                          </div>
                        )}
                      </td>

                      {/* Credentials & Tokens */}
                      <td className="max-w-[290px] space-y-1.5 px-3 py-3">
                        {row.cms_login_email && (
                          <div className="flex items-center gap-1.5 text-[11px]">
                            <Mail className="h-3 w-3 shrink-0 text-sky-400" />
                            <span className="truncate font-mono text-zinc-200" title={row.cms_login_email}>
                              {row.cms_login_email}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopyField(
                                  `${row.row_id}-email`,
                                  row.cms_login_email,
                                  "Email đăng nhập",
                                )
                              }
                              className="shrink-0 text-zinc-500 hover:text-white"
                              title="Copy Email"
                            >
                              {copiedKey === `${row.row_id}-email` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        )}

                        {row.cms_password && (
                          <div className="flex items-center gap-1.5 text-[11px]">
                            <KeyRound className="h-3 w-3 shrink-0 text-amber-400" />
                            <span className="text-[10px] text-zinc-500">Pass:</span>
                            <span className="truncate font-mono text-amber-200">
                              {revealed ? row.cms_password : "••••••••••"}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopyField(
                                  `${row.row_id}-pass`,
                                  row.cms_password,
                                  "Mật khẩu CMS",
                                )
                              }
                              className="shrink-0 text-zinc-500 hover:text-white"
                              title="Copy Mật khẩu"
                            >
                              {copiedKey === `${row.row_id}-pass` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        )}

                        {row.api_token && (
                          <div className="flex items-center gap-1.5 text-[11px]">
                            <KeyRound className="h-3 w-3 shrink-0 text-indigo-400" />
                            <span className="text-[10px] text-zinc-500">Token:</span>
                            <span
                              className="truncate font-mono text-indigo-200"
                              title={revealed ? row.api_token : "Bấm icon mắt để hiện"}
                            >
                              {revealed ? row.api_token : maskValue(row.api_token)}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopyField(
                                  `${row.row_id}-token`,
                                  row.api_token,
                                  "API Token",
                                )
                              }
                              className="shrink-0 text-zinc-500 hover:text-white"
                              title="Copy API Token"
                            >
                              {copiedKey === `${row.row_id}-token` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        )}

                        {row.upload_token && (
                          <div className="flex items-center gap-1.5 text-[11px]">
                            <KeyRound className="h-3 w-3 shrink-0 text-emerald-400" />
                            <span className="text-[10px] text-zinc-500">Upload:</span>
                            <span className="truncate font-mono text-emerald-200">
                              {revealed ? row.upload_token : maskValue(row.upload_token)}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void handleCopyField(
                                  `${row.row_id}-upload`,
                                  row.upload_token,
                                  "Upload Token",
                                )
                              }
                              className="shrink-0 text-zinc-500 hover:text-white"
                              title="Copy Upload Token"
                            >
                              {copiedKey === `${row.row_id}-upload` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        )}

                        {!row.cms_login_email &&
                          !row.cms_password &&
                          !row.api_token &&
                          !row.upload_token && (
                            <span className="text-[11px] italic text-zinc-500">
                              Chưa nhập token / tài khoản
                            </span>
                          )}
                      </td>

                      {/* Publish Options */}
                      <td className="px-3 py-3 text-[11px] text-zinc-300">
                        <div className="flex flex-wrap gap-1">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                              row.cms_publish_status === "draft"
                                ? "bg-amber-500/15 text-amber-300"
                                : "bg-emerald-500/15 text-emerald-300"
                            }`}
                          >
                            {row.cms_publish_status === "draft" ? "Bản nháp" : "Công khai"}
                          </span>
                          {row.cms_provider === "ttc_studio" && (
                            <span className="rounded bg-fuchsia-500/15 px-1.5 py-0.5 text-[10px] text-fuchsia-200">
                              {row.cms_studio_chapter_mode === "single_post"
                                ? "Gộp 1 bài"
                                : "Tách từng chương"}
                            </span>
                          )}
                          {row.auto_translate_en && (
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                              Dịch EN
                            </span>
                          )}
                          {row.auto_download_images && (
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                              Tải ảnh
                            </span>
                          )}
                        </div>
                        <div className="mt-1 space-y-0.5 text-[10px] text-zinc-400">
                          {row.default_author && <div>Tác giả: {row.default_author}</div>}
                          {row.default_category_id && (
                            <div>Category ID: {row.default_category_id}</div>
                          )}
                          {row.default_max_chapters && (
                            <div>Tối đa: {row.default_max_chapters} chương</div>
                          )}
                        </div>
                      </td>

                      {/* Actions */}
                      <td className="whitespace-nowrap px-3 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {hasSecret && (
                            <button
                              type="button"
                              onClick={() => toggleRowReveal(row.row_id)}
                              title={revealed ? "Ẩn bí mật dòng này" : "Hiện bí mật dòng này"}
                              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800"
                            >
                              {revealed ? (
                                <EyeOff className="h-3.5 w-3.5 text-amber-300" />
                              ) : (
                                <Eye className="h-3.5 w-3.5 text-zinc-400" />
                              )}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() =>
                              void handleCopyField(
                                `${row.row_id}-all`,
                                formatSummaryForClipboard(row),
                                `toàn bộ cấu hình của ${row.user_name || row.machine_id}`,
                              )
                            }
                            title="Copy toàn bộ cấu hình"
                            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800"
                          >
                            {copiedKey === `${row.row_id}-all` ? (
                              <Check className="h-3 w-3 text-emerald-400" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                            Copy
                          </button>
                          <button
                            type="button"
                            onClick={() => setDetailRow(row)}
                            className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25"
                          >
                            <Info className="h-3 w-3" />
                            Chi tiết
                          </button>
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

      {/* Detail Modal */}
      {detailRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-5 shadow-2xl">
            <div className="flex items-start justify-between gap-3 border-b border-zinc-800 pb-3.5">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold text-white">
                    Chi tiết cấu hình đăng bài —{" "}
                    {detailRow.user_name || detailRow.device_name || detailRow.machine_id}
                  </h3>
                  <span
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-semibold ${getProviderMeta(detailRow).badgeCls}`}
                  >
                    {getProviderMeta(detailRow).label}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-zinc-400">
                  {detailRow.machine_id}
                  {detailRow.contact ? ` · ${detailRow.contact}` : ""}
                  {detailRow.device_name ? ` · ${detailRow.device_name}` : ""}
                  {detailRow.app_version ? ` · v${detailRow.app_version}` : ""}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDetailRow(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="mt-4 space-y-4">
              {/* Key fields grid */}
              <div className="grid gap-3 sm:grid-cols-2">
                <DetailField
                  label="API Base URL / Origin"
                  value={detailRow.api_base_url}
                  onCopy={() =>
                    void handleCopyField("modal-url", detailRow.api_base_url, "API Base URL")
                  }
                  copied={copiedKey === "modal-url"}
                />
                <DetailField
                  label="Website Domain"
                  value={detailRow.website_domain}
                  onCopy={() =>
                    void handleCopyField("modal-domain", detailRow.website_domain, "Website Domain")
                  }
                  copied={copiedKey === "modal-domain"}
                />
                <DetailField
                  label="CMS Login Email / Tài khoản"
                  value={detailRow.cms_login_email}
                  onCopy={() =>
                    void handleCopyField("modal-email", detailRow.cms_login_email, "Email đăng nhập")
                  }
                  copied={copiedKey === "modal-email"}
                />
                <DetailField
                  label="Mật khẩu CMS"
                  value={detailRow.cms_password}
                  isSecret
                  revealed={isRowRevealed(detailRow.row_id)}
                  onToggleReveal={() => toggleRowReveal(detailRow.row_id)}
                  onCopy={() =>
                    void handleCopyField("modal-pass", detailRow.cms_password, "Mật khẩu CMS")
                  }
                  copied={copiedKey === "modal-pass"}
                />
                <DetailField
                  label="API Token"
                  value={detailRow.api_token}
                  isSecret
                  revealed={isRowRevealed(detailRow.row_id)}
                  onToggleReveal={() => toggleRowReveal(detailRow.row_id)}
                  onCopy={() =>
                    void handleCopyField("modal-token", detailRow.api_token, "API Token")
                  }
                  copied={copiedKey === "modal-token"}
                />
                <DetailField
                  label="Upload Token"
                  value={detailRow.upload_token}
                  isSecret
                  revealed={isRowRevealed(detailRow.row_id)}
                  onToggleReveal={() => toggleRowReveal(detailRow.row_id)}
                  onCopy={() =>
                    void handleCopyField("modal-upload", detailRow.upload_token, "Upload Token")
                  }
                  copied={copiedKey === "modal-upload"}
                />
                <DetailField label="Target Site ID (TTC Studio)" value={detailRow.cms_target_site_id} />
                <DetailField
                  label="Trạng thái bài đăng"
                  value={detailRow.cms_publish_status === "draft" ? "Bản nháp (draft)" : "Công khai (published)"}
                />
                <DetailField
                  label="Kiểu đăng chương (TTC Studio)"
                  value={
                    detailRow.cms_studio_chapter_mode === "single_post"
                      ? "Gộp 1 bài viết (single_post)"
                      : "Tách từng chương liên kết (per_chapter_linked)"
                  }
                />
                <DetailField label="Tác giả mặc định" value={detailRow.default_author} />
                <DetailField label="Category ID mặc định" value={detailRow.default_category_id} />
                <DetailField label="Tag IDs mặc định" value={detailRow.default_tag_ids_json} />
                <DetailField label="Giới hạn chương tối đa" value={detailRow.default_max_chapters} />
                <DetailField
                  label="Tùy chọn cào & dịch"
                  value={`Tải ảnh: ${detailRow.auto_download_images ? "Có" : "Không"} · Dịch EN: ${detailRow.auto_translate_en ? "Có" : "Không"}`}
                />
                <DetailField
                  label="Thư mục lưu truyện cục bộ"
                  value={detailRow.story_output_dir}
                  className="sm:col-span-2"
                />
                <DetailField
                  label="Lần cập nhật gần nhất (VN)"
                  value={`${detailRow.time_label} (${formatEventSource(detailRow.event_source)})`}
                />
                <DetailField label="Mã băm cấu hình (SHA-256)" value={detailRow.config_hash} />
              </div>

              {/* Per-machine history preview */}
              {detailMachineHistory.length > 0 && (
                <div className="space-y-2 border-t border-zinc-800 pt-3">
                  <div className="flex items-center justify-between">
                    <div className="text-xs font-semibold text-zinc-200">
                      Lịch sử thay đổi của máy này ({detailMachineHistory.length} bản ghi gần nhất)
                    </div>
                  </div>
                  <div className="max-h-56 overflow-y-auto rounded-xl border border-zinc-800 bg-zinc-950/70">
                    <table className="w-full text-left text-[11px]">
                      <thead>
                        <tr className="border-b border-zinc-800 text-[10px] text-zinc-500">
                          <th className="px-3 py-2">Thời gian (VN)</th>
                          <th className="px-3 py-2">CMS</th>
                          <th className="px-3 py-2">Domain / URL</th>
                          <th className="px-3 py-2">Email / Token</th>
                          <th className="px-3 py-2">Nguồn</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-800/60">
                        {detailMachineHistory.map((h) => {
                          const hp = getProviderMeta(h);
                          const rev = isRowRevealed(detailRow.row_id);
                          return (
                            <tr key={h.row_id} className="hover:bg-zinc-900/60">
                              <td className="whitespace-nowrap px-3 py-2 font-mono text-zinc-300">
                                {h.timestamp_vn || h.date_vn}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2">
                                <span
                                  className={`rounded border px-1.5 py-0.5 text-[10px] ${hp.badgeCls}`}
                                >
                                  {hp.label}
                                </span>
                              </td>
                              <td className="max-w-[200px] truncate px-3 py-2 text-zinc-200">
                                {h.website_domain || h.api_base_url || "—"}
                              </td>
                              <td className="max-w-[180px] truncate px-3 py-2 font-mono text-zinc-400">
                                {h.cms_login_email
                                  ? h.cms_login_email
                                  : h.api_token
                                    ? rev
                                      ? h.api_token
                                      : maskValue(h.api_token)
                                    : "—"}
                              </td>
                              <td className="whitespace-nowrap px-3 py-2 text-zinc-400">
                                {formatEventSource(h.event_source)}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-zinc-800 pt-3">
                <button
                  type="button"
                  onClick={() =>
                    void handleCopyField(
                      "modal-copy-all",
                      formatSummaryForClipboard(detailRow),
                      "toàn bộ cấu hình đăng bài",
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
                >
                  {copiedKey === "modal-copy-all" ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  Copy toàn bộ cấu hình
                </button>
                <button
                  type="button"
                  onClick={() => setDetailRow(null)}
                  className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                >
                  Đóng
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

interface DetailFieldProps {
  label: string;
  value?: string;
  isSecret?: boolean;
  revealed?: boolean;
  onToggleReveal?: () => void;
  onCopy?: () => void;
  copied?: boolean;
  className?: string;
}

function DetailField({
  label,
  value,
  isSecret,
  revealed,
  onToggleReveal,
  onCopy,
  copied,
  className = "",
}: DetailFieldProps) {
  const display = !value
    ? "—"
    : isSecret && !revealed
      ? maskValue(value)
      : value;

  return (
    <div className={`rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 ${className}`}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] font-medium uppercase tracking-wide text-zinc-500">
          {label}
        </span>
        {value && (
          <div className="flex items-center gap-1.5">
            {isSecret && onToggleReveal && (
              <button
                type="button"
                onClick={onToggleReveal}
                className="text-zinc-400 hover:text-amber-300"
                title={revealed ? "Ẩn" : "Hiện"}
              >
                {revealed ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </button>
            )}
            {onCopy && (
              <button
                type="button"
                onClick={onCopy}
                className="text-zinc-400 hover:text-white"
                title={`Copy ${label}`}
              >
                {copied ? (
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
              </button>
            )}
          </div>
        )}
      </div>
      <div
        className={`mt-1 break-all font-mono text-xs ${
          !value ? "text-zinc-600" : isSecret ? "text-amber-200" : "text-zinc-100"
        }`}
      >
        {display}
      </div>
    </div>
  );
}
