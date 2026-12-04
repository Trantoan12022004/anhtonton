import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  CheckCircle2,
  Cpu,
  Database,
  ExternalLink,
  Film,
  FolderOpen,
  RefreshCw,
  RotateCw,
  Sparkles,
  XCircle,
} from "lucide-react";
import { fetchHealth } from "./api";
import { getBackendBaseUrl } from "../../shared/api/client";
import { useAppUpdater } from "../updater/useAppUpdater";

export function SystemOverview() {
  const [selectedFolder, setSelectedFolder] = useState<string | null>(null);
  const updater = useAppUpdater();

  const healthQuery = useQuery({
    queryKey: ["system-health"],
    queryFn: fetchHealth,
    refetchInterval: 15000,
    retry: 1,
  });

  const handleOpenSwagger = async () => {
    const baseUrl = await getBackendBaseUrl();
    const docsUrl = `${baseUrl}/docs`;
    if (window.desktopApi) {
      await window.desktopApi.openInAppBrowser(docsUrl, {
        title: "Anhtonton Studio — Swagger API",
        width: 1080,
        height: 760,
      });
    } else {
      window.open(docsUrl, "_blank", "noopener,noreferrer");
    }
  };

  const handlePickFolder = async () => {
    if (!window.desktopApi) return;
    const picked = await window.desktopApi.selectDirectory();
    if (picked) setSelectedFolder(picked);
  };

  const data = healthQuery.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            System &amp; Health
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Kiểm tra kết nối Desktop Frontend (Electron) với Local Backend (FastAPI), SQLite và FFmpeg.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleOpenSwagger()}
            className="inline-flex items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm font-medium text-zinc-200 transition hover:border-zinc-700 hover:bg-zinc-800"
          >
            <ExternalLink className="h-4 w-4" />
            Swagger API
          </button>
          <button
            type="button"
            onClick={() => void healthQuery.refetch()}
            disabled={healthQuery.isFetching}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${healthQuery.isFetching ? "animate-spin" : ""}`}
            />
            Kiểm tra lại
          </button>
        </div>
      </div>

      {healthQuery.isError && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200">
          <div className="flex items-center gap-2 font-medium text-rose-300">
            <XCircle className="h-4 w-4" />
            Không kết nối được tới Local Backend (http://127.0.0.1:8765)
          </div>
          <p className="mt-1 text-rose-200/80">
            Hãy chạy lệnh <code className="rounded bg-black/40 px-1.5 py-0.5">npm run dev:backend</code> ở terminal thư mục gốc rồi bấm &ldquo;Kiểm tra lại&rdquo;.
          </p>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <StatusCard
          icon={<Activity className="h-5 w-5 text-indigo-400" />}
          label="Backend FastAPI"
          ok={Boolean(data && data.status === "ok")}
          value={data ? `v${data.app_version} (Python ${data.python_version})` : "Offline"}
          detail={data ? `${data.os} · ${data.environment}` : "Chưa kết nối"}
        />

        <StatusCard
          icon={<Database className="h-5 w-5 text-emerald-400" />}
          label="SQLite Database"
          ok={Boolean(data?.database.connected)}
          value={
            data?.database.connected
              ? `Connected (${(data.database.journal_mode ?? "default").toUpperCase()})`
              : "Disconnected"
          }
          detail={data?.database.error ?? "Local WAL mode sẵn sàng"}
        />

        <StatusCard
          icon={<Film className="h-5 w-5 text-amber-400" />}
          label="FFmpeg Engine"
          ok={Boolean(data?.ffmpeg.available)}
          value={data?.ffmpeg.available ? "Sẵn sàng" : "Chưa tìm thấy"}
          detail={data?.ffmpeg.version ?? data?.ffmpeg.error ?? "Đang kiểm tra..."}
        />

        <StatusCard
          icon={<Cpu className="h-5 w-5 text-sky-400" />}
          label="Media Worker Pool"
          ok={Boolean(data)}
          value={data ? `${data.max_concurrent_video_jobs} luồng song song` : "—"}
          detail={data?.media_dir ?? "Chưa tải cấu hình"}
        />
      </div>

      {window.desktopApi && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="flex items-center gap-1.5 text-sm font-medium text-zinc-200">
                  <Sparkles className="h-4 w-4 text-indigo-400" />
                  Cập nhật tự động (v{updater.status.currentVersion})
                </h2>
                <p className="mt-0.5 text-xs text-zinc-400">
                  {updater.status.phase === "dev-disabled"
                    ? "Đang chạy ở chế độ Dev — tính năng tự cập nhật hoạt động trên bản cài .exe."
                    : updater.status.phase === "available"
                      ? `Đã có phiên bản mới v${updater.status.availableVersion}!`
                      : updater.status.phase === "downloading"
                        ? `Đang tải v${updater.status.availableVersion} (${updater.status.percent.toFixed(0)}%)...`
                        : updater.status.phase === "downloaded"
                          ? `Đã tải xong v${updater.status.availableVersion} — sẵn sàng khởi động lại để cài.`
                          : updater.status.phase === "not-available"
                            ? "Bạn đang sử dụng phiên bản mới nhất."
                            : updater.status.error
                              ? `Lỗi: ${updater.status.error}`
                              : "Tự động kiểm tra bản phát hành mới từ GitHub Releases."}
                </p>
              </div>
              <div className="flex items-center gap-2">
                {updater.status.phase === "downloaded" ? (
                  <button
                    type="button"
                    onClick={() => void updater.quitAndInstall()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                  >
                    <RotateCw className="h-3.5 w-3.5" />
                    Tắt app &amp; Cài bản mới
                  </button>
                ) : updater.status.phase === "available" ? (
                  <button
                    type="button"
                    onClick={() => void updater.downloadUpdate(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    Tải &amp; Cập nhật v{updater.status.availableVersion}
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={
                      updater.status.phase === "checking" ||
                      updater.status.phase === "downloading" ||
                      updater.status.phase === "dev-disabled"
                    }
                    onClick={() => void updater.checkForUpdates()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${updater.status.phase === "checking" ? "animate-spin" : ""}`}
                    />
                    Kiểm tra cập nhật
                  </button>
                )}
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-medium text-zinc-200">
                  Kiểm tra tích hợp Windows Desktop (Electron IPC)
                </h2>
                <p className="mt-0.5 text-xs text-zinc-400">
                  {selectedFolder
                    ? `Thư mục đã chọn: ${selectedFolder}`
                    : "Thử mở hộp thoại chọn thư mục lưu trữ local của Windows."}
                </p>
              </div>
              <button
                type="button"
                onClick={() => void handlePickFolder()}
                className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700"
              >
                <FolderOpen className="h-4 w-4" />
                Chọn thư mục Windows
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-base font-medium text-white">
            Kiến trúc Module (Lộ trình nhánh tính năng)
          </h2>
          <span className="text-xs text-zinc-400">
            Mỗi tính năng phát triển trên 1 nhánh <code>feat/*</code>
          </span>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          {(data?.modules ?? []).map((mod) => {
            const active = mod.status === "active";
            return (
              <div
                key={mod.id}
                className="flex items-start justify-between gap-3 rounded-lg border border-zinc-800/80 bg-zinc-950/60 p-4"
              >
                <div>
                  <div className="font-medium text-zinc-100">{mod.name}</div>
                  <p className="mt-1 text-xs leading-relaxed text-zinc-400">
                    {mod.description}
                  </p>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                    active
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-zinc-800 text-zinc-400"
                  }`}
                >
                  {active ? "Active" : "Planned"}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

interface StatusCardProps {
  icon: React.ReactNode;
  label: string;
  ok: boolean;
  value: string;
  detail: string;
}

function StatusCard({ icon, label, ok, value, detail }: StatusCardProps) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-zinc-400">
          {icon}
          <span>{label}</span>
        </div>
        {ok ? (
          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
        ) : (
          <XCircle className="h-4 w-4 text-zinc-600" />
        )}
      </div>
      <div className="mt-3 text-base font-semibold text-white">{value}</div>
      <div className="mt-1 truncate text-xs text-zinc-400" title={detail}>
        {detail}
      </div>
    </div>
  );
}
