import { useCallback, useEffect, useState } from "react";
import {
  ClipboardList,
  Film,
  Globe,
  LogOut,
  Package,
  RefreshCw,
  ShieldCheck,
  Users,
} from "lucide-react";
import { fetchAdminDashboard } from "./api/adminApi";
import { AuditLogView } from "./components/AuditLogView";
import { AutoReelsLogsView } from "./components/AutoReelsLogsView";
import { DashboardStats, type StatFilterKey } from "./components/DashboardStats";
import { LicenseTable } from "./components/LicenseTable";
import { LoginScreen } from "./components/LoginScreen";
import { PlansManager } from "./components/PlansManager";
import { PostingConfigsView } from "./components/PostingConfigsView";
import { DEFAULT_LICENSE_SHEET_URL } from "./config";
import type {
  AdminCredentials,
  AdminLicenseRecord,
  AdminPlanItem,
  AuditLogEntry,
} from "./types";

const STORAGE_KEY = "autoreel_license_admin_creds_v1";

function loadSavedCreds(): AdminCredentials | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY) || sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<AdminCredentials>;
    if (parsed.sheetUrl && parsed.passcode) {
      return { sheetUrl: parsed.sheetUrl, passcode: parsed.passcode };
    }
  } catch {
    // Ignore corrupt storage
  }
  return null;
}

export function App() {
  const [creds, setCreds] = useState<AdminCredentials | null>(() => loadSavedCreds());
  const [tab, setTab] = useState<
    "licenses" | "autoreels" | "posting_configs" | "plans" | "logs"
  >("licenses");
  const [filterKey, setFilterKey] = useState<StatFilterKey>("all");
  const [licenses, setLicenses] = useState<AdminLicenseRecord[]>([]);
  const [plans, setPlans] = useState<AdminPlanItem[]>([]);
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const loadDashboard = useCallback(async (activeCreds: AdminCredentials) => {
    setLoading(true);
    try {
      const data = await fetchAdminDashboard(activeCreds);
      setLicenses(data.licenses || []);
      setPlans(data.plans || []);
      setLogs(data.audit_logs || []);
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Không thể tải dữ liệu từ Google Sheets.",
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (creds) {
      void loadDashboard(creds);
    }
  }, [creds, loadDashboard]);

  const handleLoggedIn = (next: AdminCredentials, remember: boolean) => {
    const encoded = JSON.stringify(next);
    sessionStorage.setItem(STORAGE_KEY, encoded);
    if (remember) {
      localStorage.setItem(STORAGE_KEY, encoded);
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
    setCreds(next);
    setBanner(null);
  };

  const handleLogout = () => {
    localStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(STORAGE_KEY);
    setCreds(null);
    setLicenses([]);
    setPlans([]);
    setLogs([]);
  };

  if (!creds) {
    return (
      <LoginScreen
        initialSheetUrl={DEFAULT_LICENSE_SHEET_URL}
        onLoggedIn={handleLoggedIn}
      />
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="border-b border-zinc-800 bg-zinc-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-semibold text-white">
                AutoReel Studio — License Admin
              </div>
              <div className="text-[11px] text-zinc-500">
                Quản lý yêu cầu cấp quyền, gia hạn &amp; gói kích hoạt
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void loadDashboard(creds)}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Làm mới
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-400 hover:bg-zinc-800 hover:text-white"
            >
              <LogOut className="h-3.5 w-3.5" />
              Đăng xuất
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {banner && (
          <div
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${
              banner.tone === "ok"
                ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                : "border-rose-500/35 bg-rose-500/10 text-rose-200"
            }`}
          >
            <span>{banner.text}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="opacity-70 hover:opacity-100"
            >
              Đóng
            </button>
          </div>
        )}

        <DashboardStats
          licenses={licenses}
          activeFilter={filterKey}
          onSelectFilter={(k) => {
            setFilterKey(k);
            setTab("licenses");
          }}
        />

        <div className="flex flex-wrap gap-2 border-b border-zinc-800 pb-3">
          <button
            type="button"
            onClick={() => setTab("licenses")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === "licenses"
                ? "bg-indigo-600/20 text-indigo-200"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <Users className="h-4 w-4" />
            Yêu cầu &amp; Bản quyền ({licenses.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("autoreels")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === "autoreels"
                ? "bg-emerald-600/20 text-emerald-200"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <Film className="h-4 w-4" />
            Nguồn Reels (AutoReels)
          </button>
          <button
            type="button"
            onClick={() => setTab("posting_configs")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === "posting_configs"
                ? "bg-sky-600/20 text-sky-200"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <Globe className="h-4 w-4" />
            Cấu hình đăng bài
          </button>
          <button
            type="button"
            onClick={() => setTab("plans")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === "plans"
                ? "bg-indigo-600/20 text-indigo-200"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <Package className="h-4 w-4" />
            Gói kích hoạt ({plans.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("logs")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === "logs"
                ? "bg-indigo-600/20 text-indigo-200"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <ClipboardList className="h-4 w-4" />
            Nhật ký ({logs.length})
          </button>
        </div>

        {tab === "licenses" ? (
          <LicenseTable
            creds={creds}
            licenses={licenses}
            plans={plans}
            filterKey={filterKey}
            onRefresh={() => loadDashboard(creds)}
            onBanner={(tone, text) => setBanner({ tone, text })}
          />
        ) : tab === "autoreels" ? (
          <AutoReelsLogsView
            creds={creds}
            onBanner={(tone, text) => setBanner({ tone, text })}
          />
        ) : tab === "posting_configs" ? (
          <PostingConfigsView
            creds={creds}
            onBanner={(tone, text) => setBanner({ tone, text })}
          />
        ) : tab === "plans" ? (
          <PlansManager
            creds={creds}
            plans={plans}
            onRefresh={() => loadDashboard(creds)}
            onBanner={(tone, text) => setBanner({ tone, text })}
          />
        ) : (
          <AuditLogView logs={logs} />
        )}
      </main>
    </div>
  );
}
