import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Coins,
  ExternalLink,
  KeyRound,
  Loader2,
  LogIn,
  RefreshCw,
  Server,
  Sparkles,
  Trash2,
  Zap,
} from "lucide-react";
import {
  estimateDopieCost,
  fetchAiVideoSettings,
  fetchDopieStatus,
  fetchTtdSessionStatus,
  updateAiVideoSettings,
} from "./api";
import type {
  DopieAspectRatio,
  DopieMuse2Config,
  DopieServerStatusItem,
} from "./types";

interface AiVideoType2PanelProps {
  enabled: boolean;
  onToggleEnabled: (next: boolean) => void;
  pauseBeforeGenerate: boolean;
  onChangePauseBeforeGenerate: (next: boolean) => void;
  config: DopieMuse2Config;
  onChangeConfig: (next: DopieMuse2Config) => void;
  reelsCount: number;
  onDopieConfiguredChange?: (configured: boolean) => void;
}

const RESOLUTION_LABELS: Record<string, string> = {
  "720p": "720p (Gốc · Nhanh & Tiết kiệm)",
  "1080p": "1080p (HD gốc)",
  "1080p-upscale": "1080p Upscale",
  "2k": "2K (Gốc)",
  "2k-upscale": "2K Upscale",
  "2k-sv58-upscale": "2K SV58 Upscale",
  "4k": "4K (Gốc)",
  "4k-upscale": "4K Upscale",
  "4k-sv58-upscale": "4K SV58 Upscale",
};

const DEFAULT_RESOLUTIONS = [
  "720p",
  "1080p-upscale",
  "2k-upscale",
  "2k-sv58-upscale",
  "4k-upscale",
  "4k-sv58-upscale",
];

const ASPECT_RATIO_LABELS: Record<string, string> = {
  "9:16": "9:16 (Reels dọc)",
  "16:9": "16:9 (Ngang)",
  "1:1": "1:1 (Vuông)",
  "3:4": "3:4",
  "4:3": "4:3",
  "21:9": "21:9 (Điện ảnh)",
};

const DEFAULT_ASPECT_RATIOS: DopieAspectRatio[] = ["9:16", "16:9", "1:1", "3:4", "4:3", "21:9"];

const QUICK_COUNTS = [1, 2, 3, 5];
const DEFAULT_QUICK_DURATIONS = [5, 8, 10, 12, 15];

async function openInAppWindow(url: string, title: string): Promise<void> {
  if (window.desktopApi?.openInAppBrowser) {
    await window.desktopApi.openInAppBrowser(url, {
      title,
      width: 1180,
      height: 820,
    });
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

function formatMoney(val: number | null | undefined, currency = "VND"): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  const formatted = new Intl.NumberFormat("vi-VN", {
    maximumFractionDigits: 2,
  }).format(val);
  return `${formatted} ${currency}`;
}

function isServerHealthy(s: DopieServerStatusItem): boolean {
  const st = (s.status || "").toLowerCase();
  return s.enabled && !s.maintenance && (st === "healthy" || st === "online" || st === "active");
}

function formatServerPriceSummary(s: DopieServerStatusItem): string {
  const cur = s.currency || "VND";
  const fmt = (n: number) => new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 }).format(n);
  if (!s.supports_duration) {
    const flat = s.default_price ?? s.min_price;
    return flat != null ? `trọn gói ${fmt(flat)} ${cur}` : "";
  }
  if (s.price_10s != null && s.min_price != null && Math.abs(s.price_10s - s.min_price) > 1) {
    return `từ ${fmt(s.min_price)} · ~${fmt(s.price_10s)} ${cur}/10s`;
  }
  const p = s.price_10s ?? s.min_price ?? s.default_price;
  return p != null ? `~${fmt(p)} ${cur}` : "";
}

export function AiVideoType2Panel({
  enabled,
  onToggleEnabled,
  pauseBeforeGenerate,
  onChangePauseBeforeGenerate,
  config,
  onChangeConfig,
  reelsCount,
  onDopieConfiguredChange,
}: AiVideoType2PanelProps) {
  const queryClient = useQueryClient();
  const [showKeyEditor, setShowKeyEditor] = useState(false);
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const [keyNotice, setKeyNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [hydratedDefaults, setHydratedDefaults] = useState(false);
  const [refreshingServers, setRefreshingServers] = useState(false);

  const settingsQuery = useQuery({
    queryKey: ["studio-ai-video-settings"],
    queryFn: fetchAiVideoSettings,
  });

  const dopieStatusQuery = useQuery({
    queryKey: ["studio-ai-video-dopie-status"],
    queryFn: () => fetchDopieStatus(false),
    enabled,
    staleTime: 25_000,
  });

  const ttdStatusQuery = useQuery({
    queryKey: ["studio-ai-video-ttd-status"],
    queryFn: fetchTtdSessionStatus,
    enabled,
    staleTime: 15_000,
  });

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    onDopieConfiguredChange?.(s.has_dopie_api_key);
    if (!hydratedDefaults) {
      setHydratedDefaults(true);
      onChangeConfig({
        ...config,
        model: s.dopie_default_model || "auto",
        server_id: s.dopie_default_server_id || "auto",
        resolution: s.dopie_default_resolution || "720p",
        aspect_ratio: s.dopie_default_aspect_ratio || "9:16",
        duration: s.dopie_default_duration || 10,
        videos_per_prompt: s.dopie_default_videos_per_prompt || 1,
      });
    }
  }, [settingsQuery.data, hydratedDefaults]);

  // Refresh TTD login status when app regains focus after user logs into ttdtools.site
  useEffect(() => {
    if (!enabled) return;
    const onFocus = () => {
      void queryClient.invalidateQueries({ queryKey: ["studio-ai-video-ttd-status"] });
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [enabled, queryClient]);

  const effectiveReels = Math.max(1, reelsCount);
  const hasDopieKey = Boolean(settingsQuery.data?.has_dopie_api_key);
  const dopieStatus = dopieStatusQuery.data;
  const allServers = dopieStatus?.servers ?? [];

  const recommendedServer = useMemo(() => {
    if (!allServers.length) return null;
    return (
      allServers.find((s) => s.is_recommended) ??
      allServers.find((s) => s.model_id === dopieStatus?.recommended_model_id) ??
      allServers.find(isServerHealthy) ??
      allServers[0]
    );
  }, [allServers, dopieStatus?.recommended_model_id]);

  const isAutoOptimal = config.model === "auto" || !config.model;

  const activeServer: DopieServerStatusItem | null = useMemo(() => {
    if (!allServers.length) return null;
    if (isAutoOptimal) return recommendedServer;
    return (
      allServers.find(
        (s) =>
          s.model_id === config.model &&
          (config.server_id === "auto" || s.server_id.toLowerCase() === config.server_id.toLowerCase()),
      ) ??
      allServers.find((s) => s.model_id === config.model) ??
      recommendedServer
    );
  }, [allServers, isAutoOptimal, config.model, config.server_id, recommendedServer]);

  const availableResolutions = useMemo(() => {
    const list = activeServer?.supported_resolutions?.length
      ? activeServer.supported_resolutions
      : DEFAULT_RESOLUTIONS;
    return Array.from(new Set(list));
  }, [activeServer]);

  const availableAspectRatios = useMemo(() => {
    const list = activeServer?.supported_aspect_ratios?.length
      ? (activeServer.supported_aspect_ratios as DopieAspectRatio[])
      : DEFAULT_ASPECT_RATIOS;
    return Array.from(new Set(list));
  }, [activeServer]);

  const quickDurations = useMemo(() => {
    if (!activeServer) return DEFAULT_QUICK_DURATIONS;
    if (!activeServer.supports_duration) return [];
    if (!activeServer.duration_is_continuous && activeServer.duration_options.length > 0) {
      return activeServer.duration_options;
    }
    const dMin = activeServer.duration_min ?? 4;
    const dMax = activeServer.duration_max ?? 60;
    const candidates = Array.from(
      new Set([dMin, 5, 8, 10, 15, 30, dMax].filter((d) => d >= dMin && d <= dMax)),
    ).sort((a, b) => a - b);
    return candidates.slice(0, 6);
  }, [activeServer]);

  const durMin = activeServer?.duration_min ?? 1;
  const durMax = activeServer?.duration_max ?? 60;
  const isDiscreteDuration = Boolean(
    activeServer &&
      activeServer.supports_duration &&
      !activeServer.duration_is_continuous &&
      activeServer.duration_options.length > 0,
  );

  // Keep config duration/resolution/aspect_ratio strictly valid for the active server
  useEffect(() => {
    if (!activeServer) return;
    let nextDur = config.duration;
    let nextRes = config.resolution;
    let nextAr = config.aspect_ratio;

    if (activeServer.supports_duration) {
      if (activeServer.duration_options.length > 0) {
        if (!activeServer.duration_options.includes(nextDur)) {
          nextDur = activeServer.duration_options.reduce((best, cur) =>
            Math.abs(cur - nextDur) < Math.abs(best - nextDur) ? cur : best,
          );
        }
      } else {
        const mn = activeServer.duration_min ?? 1;
        const mx = activeServer.duration_max ?? 60;
        if (nextDur < mn || nextDur > mx) {
          nextDur = Math.max(mn, Math.min(mx, nextDur));
        }
      }
    }
    if (
      activeServer.supported_resolutions.length > 0 &&
      !activeServer.supported_resolutions.includes(nextRes)
    ) {
      nextRes = activeServer.supported_resolutions[0];
    }
    if (
      activeServer.supported_aspect_ratios.length > 0 &&
      !activeServer.supported_aspect_ratios.includes(nextAr)
    ) {
      nextAr = (activeServer.supported_aspect_ratios.includes("9:16")
        ? "9:16"
        : activeServer.supported_aspect_ratios[0]) as DopieAspectRatio;
    }

    if (
      nextDur !== config.duration ||
      nextRes !== config.resolution ||
      nextAr !== config.aspect_ratio
    ) {
      onChangeConfig({
        ...config,
        duration: nextDur,
        resolution: nextRes,
        aspect_ratio: nextAr,
      });
    }
  }, [activeServer?.model_id]);

  const estimateQuery = useQuery({
    queryKey: [
      "studio-ai-video-dopie-estimate",
      config.model,
      config.server_id,
      config.resolution,
      config.aspect_ratio,
      config.duration,
      config.videos_per_prompt,
      effectiveReels,
      hasDopieKey,
    ],
    queryFn: () =>
      estimateDopieCost({
        config,
        reels_count: effectiveReels,
      }),
    enabled: enabled && hasDopieKey,
    staleTime: 30_000,
    retry: false,
  });

  const saveSettingsMutation = useMutation({
    mutationFn: updateAiVideoSettings,
    onSuccess: (updated) => {
      queryClient.setQueryData(["studio-ai-video-settings"], updated);
      onDopieConfiguredChange?.(updated.has_dopie_api_key);
      setApiKeyDraft("");
      setShowKeyEditor(false);
      setKeyNotice({
        tone: "ok",
        text: updated.has_dopie_api_key
          ? `Đã lưu cấu hình Dopie (${updated.dopie_api_key_masked || "đã cấu hình"}).`
          : "Đã xóa Dopie API Key.",
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-ai-video-dopie-status"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-ai-video-dopie-estimate"] });
    },
    onError: (err: Error) => {
      setKeyNotice({ tone: "error", text: err.message || "Không lưu được cấu hình Dopie." });
    },
  });

  const handleRefreshDopie = async () => {
    setRefreshingServers(true);
    try {
      const fresh = await fetchDopieStatus(true);
      queryClient.setQueryData(["studio-ai-video-dopie-status"], fresh);
      void queryClient.invalidateQueries({ queryKey: ["studio-ai-video-dopie-estimate"] });
    } finally {
      setRefreshingServers(false);
    }
  };

  const handleSelectServerValue = (val: string) => {
    if (val === "auto") {
      onChangeConfig({
        ...config,
        model: "auto",
        server_id: "auto",
      });
      return;
    }
    const chosen = allServers.find((s) => s.model_id === val);
    if (!chosen) return;

    let nextRes = config.resolution;
    if (chosen.supported_resolutions.length > 0 && !chosen.supported_resolutions.includes(nextRes)) {
      nextRes = chosen.supported_resolutions[0];
    }
    let nextAr = config.aspect_ratio;
    if (
      chosen.supported_aspect_ratios.length > 0 &&
      !chosen.supported_aspect_ratios.includes(nextAr)
    ) {
      nextAr = (chosen.supported_aspect_ratios.includes("9:16")
        ? "9:16"
        : chosen.supported_aspect_ratios[0]) as DopieAspectRatio;
    }
    let nextDur = config.duration;
    if (chosen.supports_duration) {
      if (chosen.duration_options.length > 0 && !chosen.duration_options.includes(nextDur)) {
        nextDur = chosen.duration_options.reduce((best, cur) =>
          Math.abs(cur - nextDur) < Math.abs(best - nextDur) ? cur : best,
        );
      } else {
        const mn = chosen.duration_min ?? 1;
        const mx = chosen.duration_max ?? 60;
        nextDur = Math.max(mn, Math.min(mx, nextDur));
      }
    }

    onChangeConfig({
      ...config,
      model: chosen.model_id,
      server_id: chosen.server_id,
      resolution: nextRes,
      aspect_ratio: nextAr,
      duration: nextDur,
    });
  };

  const saveDefaultsToBackend = () => {
    saveSettingsMutation.mutate({
      dopie_default_model: config.model,
      dopie_default_server_id: config.server_id,
      dopie_default_resolution: config.resolution,
      dopie_default_aspect_ratio: config.aspect_ratio,
      dopie_default_duration: config.duration,
      dopie_default_videos_per_prompt: config.videos_per_prompt,
    });
  };

  const ttdUrl = settingsQuery.data?.ttd_ripper_url || "https://ttdtools.site/ripper";
  const ttdStatus = ttdStatusQuery.data;
  const estimate = estimateQuery.data;
  const healthyCount =
    dopieStatus?.healthy_servers_count ?? allServers.filter(isServerHealthy).length;
  const totalCount = dopieStatus?.total_servers_count ?? allServers.length;

  return (
    <div className="space-y-3">
      {/* Main Opt-in Toggle */}
      <label
        className={`flex cursor-pointer items-start justify-between gap-3 rounded-xl border p-3 transition ${
          enabled
            ? "border-violet-500/70 bg-gradient-to-r from-violet-950/45 via-indigo-950/35 to-zinc-950/80"
            : "border-emerald-500/35 bg-emerald-950/15 hover:border-emerald-500/60"
        }`}
      >
        <div className="flex items-start gap-2.5">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => onToggleEnabled(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-zinc-600 bg-zinc-900 accent-violet-500"
          />
          <div>
            <div className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-white">
              <Bot className="h-3.5 w-3.5 text-violet-400" />
              <span>Tự động tạo video AI (TTD Ripper → Dopie Muse 2)</span>
              <span className="rounded bg-violet-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-violet-200">
                muse-2 · 1 part
              </span>
            </div>
            <p className="mt-0.5 text-[11px] text-zinc-300">
              {enabled
                ? "Mỗi Reels sau khi cào truyện & tạo Gói Nguồn sẽ tự gửi lên ttdtools.site/ripper (1 part) → lấy Prompt → gọi Dopie Muse 2 tạo K video → tải về & tự gắn vào Kho Content."
                : "Đang tắt (Kiểu 2 chuẩn): chỉ tạo Gói Nguồn (Caption + Link Chap 1 + Video mẫu đối chiếu) chờ bạn tự gắn video sau."}
            </p>
          </div>
        </div>
      </label>

      {enabled && (
        <div className="space-y-3 rounded-xl border border-violet-500/30 bg-zinc-950/75 p-3">
          {/* Connection Status Strip: TTD Ripper + Dopie AI */}
          <div className="grid gap-2 sm:grid-cols-2">
            {/* TTD Ripper Status */}
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-2.5">
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
                  1. TTD Ripper (1 part)
                </span>
                <button
                  type="button"
                  onClick={() =>
                    void queryClient.invalidateQueries({ queryKey: ["studio-ai-video-ttd-status"] })
                  }
                  className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                  title="Kiểm tra lại phiên đăng nhập TTD"
                >
                  <RefreshCw
                    className={`h-3 w-3 ${ttdStatusQuery.isFetching ? "animate-spin" : ""}`}
                  />
                </button>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
                <span
                  className={`inline-flex items-center gap-1 text-[11px] font-medium ${
                    ttdStatus?.logged_in ? "text-emerald-300" : "text-amber-300"
                  }`}
                >
                  {ttdStatus?.logged_in ? (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Đã đăng nhập
                    </>
                  ) : (
                    <>
                      <AlertTriangle className="h-3.5 w-3.5" />
                      Chưa đăng nhập
                    </>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() =>
                    void openInAppWindow(
                      ttdUrl,
                      "Đăng nhập TTD Ripper (ttdtools.site/ripper)",
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-md border border-sky-500/45 bg-sky-500/15 px-2 py-1 text-[10px] font-medium text-sky-200 hover:bg-sky-500/25"
                >
                  <LogIn className="h-3 w-3" />
                  {ttdStatus?.logged_in ? "Mở TTD Ripper" : "Đăng nhập TTD"}
                </button>
              </div>
            </div>

            {/* Dopie AI Status */}
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-2.5">
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
                  2. Dopie AI · Muse 2
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => setShowKeyEditor((v) => !v)}
                    className="inline-flex items-center gap-1 rounded border border-violet-500/40 bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-medium text-violet-200 hover:bg-violet-500/25"
                  >
                    <KeyRound className="h-2.5 w-2.5" />
                    {hasDopieKey ? "Đổi Key" : "Nhập API Key"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleRefreshDopie()}
                    className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                    title="Làm mới số dư & danh sách toàn bộ server Muse 2"
                  >
                    <RefreshCw
                      className={`h-3 w-3 ${
                        dopieStatusQuery.isFetching || refreshingServers ? "animate-spin" : ""
                      }`}
                    />
                  </button>
                </div>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
                {!hasDopieKey ? (
                  <span className="inline-flex items-center gap-1 font-medium text-rose-300">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Chưa có API Key
                  </span>
                ) : dopieStatus?.connected ? (
                  <span className="inline-flex items-center gap-1 font-semibold text-emerald-300">
                    <Coins className="h-3.5 w-3.5 text-amber-400" />
                    {formatMoney(dopieStatus.balance, dopieStatus.currency)}
                  </span>
                ) : dopieStatusQuery.isLoading ? (
                  <span className="inline-flex items-center gap-1 text-zinc-400">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Đang tải server...
                  </span>
                ) : (
                  <span className="truncate text-rose-300" title={dopieStatus?.message}>
                    {dopieStatus?.message || "Lỗi kết nối Dopie"}
                  </span>
                )}
                {totalCount > 0 && (
                  <span
                    className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300"
                    title="Số server Muse Video 2 đang hoạt động trên Dopie AI"
                  >
                    <Server className="h-2.5 w-2.5" />
                    {healthyCount}/{totalCount} server
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Inline Dopie API Key Editor */}
          {(showKeyEditor || !hasDopieKey) && (
            <div className="space-y-2 rounded-lg border border-violet-500/40 bg-violet-950/20 p-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-violet-200">
                  Dopie API Key{" "}
                  {settingsQuery.data?.dopie_api_key_masked && (
                    <span className="font-mono text-[10px] text-zinc-400">
                      ({settingsQuery.data.dopie_api_key_masked})
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() =>
                    void openInAppWindow(
                      "https://dopie.ai.vn/api-keys",
                      "Lấy Dopie API Key (dopie.ai.vn/api-keys)",
                    )
                  }
                  className="inline-flex items-center gap-1 text-[11px] text-sky-300 hover:underline"
                >
                  <ExternalLink className="h-3 w-3" />
                  Mở dopie.ai.vn/api-keys
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="password"
                  value={apiKeyDraft}
                  onChange={(e) => setApiKeyDraft(e.target.value)}
                  placeholder="Dán Dopie API Key (dk_live_...)..."
                  className="min-w-0 flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 font-mono text-xs text-white placeholder:text-zinc-500 focus:border-violet-500 focus:outline-none"
                />
                <button
                  type="button"
                  disabled={!apiKeyDraft.trim() || saveSettingsMutation.isPending}
                  onClick={() => saveSettingsMutation.mutate({ dopie_api_key: apiKeyDraft.trim() })}
                  className="rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
                >
                  {saveSettingsMutation.isPending ? "Đang lưu..." : "Lưu Key"}
                </button>
                {hasDopieKey && (
                  <button
                    type="button"
                    disabled={saveSettingsMutation.isPending}
                    onClick={() => saveSettingsMutation.mutate({ clear_dopie_api_key: true })}
                    title="Xóa API Key đã lưu"
                    className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          )}

          {keyNotice && (
            <div
              className={`flex items-center justify-between rounded-lg border px-2.5 py-1.5 text-[11px] ${
                keyNotice.tone === "ok"
                  ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                  : "border-rose-500/35 bg-rose-500/10 text-rose-200"
              }`}
            >
              <span>{keyNotice.text}</span>
              <button
                type="button"
                onClick={() => setKeyNotice(null)}
                className="ml-2 opacity-70 hover:opacity-100"
              >
                ×
              </button>
            </div>
          )}

          {/* Full-width Muse 2 Server Picker (ALL servers loaded, cheapest optimal default) */}
          <div className="space-y-1.5 rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
              <span className="inline-flex items-center gap-1.5 font-semibold text-zinc-100">
                <Server className="h-3.5 w-3.5 text-violet-400" />
                Chọn Server Muse Video 2 ({totalCount > 0 ? `${totalCount} server` : "đang tải..."})
              </span>
              {!isAutoOptimal && (
                <button
                  type="button"
                  onClick={() => handleSelectServerValue("auto")}
                  className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 hover:bg-emerald-500/25"
                >
                  <Zap className="h-2.5 w-2.5" />
                  Về mặc định rẻ nhất
                </button>
              )}
            </div>

            <select
              value={isAutoOptimal ? "auto" : config.model}
              onChange={(e) => handleSelectServerValue(e.target.value)}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-2 text-xs text-white focus:border-violet-500 focus:outline-none"
            >
              <option value="auto">
                ⚡ Tự động — Rẻ nhất &amp; Tối ưu nhất
                {recommendedServer
                  ? ` (→ ${recommendedServer.server_name} · ${recommendedServer.duration_summary} · ${formatServerPriceSummary(recommendedServer)})`
                  : ""}
              </option>
              {allServers.map((srv) => {
                const healthy = isServerHealthy(srv);
                const priceTxt = formatServerPriceSummary(srv);
                const prefix = srv.is_recommended ? "★ Rẻ nhất · " : healthy ? "" : "[Bảo trì] ";
                return (
                  <option key={srv.model_id} value={srv.model_id} disabled={!healthy}>
                    {prefix}
                    {srv.display_name} [{srv.duration_summary}]
                    {priceTxt ? ` — ${priceTxt}` : ""}
                  </option>
                );
              })}
            </select>

            {activeServer && (
              <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10.5px] text-zinc-400">
                <span className="truncate">
                  {isAutoOptimal ? "Tự động chọn: " : "Đang dùng: "}
                  <strong className="text-violet-200">{activeServer.display_name}</strong>
                </span>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                    Thời lượng: {activeServer.duration_summary}
                  </span>
                  <span className="shrink-0 text-emerald-300">
                    {formatServerPriceSummary(activeServer)}
                    {isAutoOptimal ? " · Tự failover" : ""}
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* Muse 2 Parameters Grid */}
          <div className="grid gap-2.5 sm:grid-cols-2">
            {/* Videos per prompt (K) */}
            <div className="space-y-1">
              <div className="flex items-center justify-between text-[11px]">
                <span className="font-medium text-zinc-200">Số video / 1 Prompt (K)</span>
                <div className="flex items-center gap-1">
                  {QUICK_COUNTS.map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => onChangeConfig({ ...config, videos_per_prompt: n })}
                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold transition ${
                        config.videos_per_prompt === n
                          ? "bg-violet-600 text-white"
                          : "bg-zinc-800 text-zinc-400 hover:text-white"
                      }`}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              </div>
              <input
                type="number"
                min={1}
                max={10}
                value={config.videos_per_prompt}
                onChange={(e) => {
                  const v = Math.max(1, Math.min(10, Math.floor(Number(e.target.value) || 1)));
                  onChangeConfig({ ...config, videos_per_prompt: v });
                }}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs font-semibold text-white focus:border-violet-500 focus:outline-none"
              />
            </div>

            {/* Duration (dynamically matches the exact allowed durations of the selected server) */}
            <div className="space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-1 text-[11px]">
                <span className="font-medium text-zinc-200">
                  {activeServer && !activeServer.supports_duration
                    ? "Thời lượng video"
                    : isDiscreteDuration
                      ? `Thời lượng (${activeServer?.duration_options.length ?? 0} mốc cho phép)`
                      : `Thời lượng (${durMin}–${durMax}s · từng giây)`}
                </span>
                {!isDiscreteDuration && quickDurations.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1">
                    {quickDurations.map((sec) => (
                      <button
                        key={sec}
                        type="button"
                        onClick={() => onChangeConfig({ ...config, duration: sec })}
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold transition ${
                          config.duration === sec
                            ? "bg-violet-600 text-white"
                            : "bg-zinc-800 text-zinc-400 hover:text-white"
                        }`}
                      >
                        {sec}s
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {activeServer && !activeServer.supports_duration ? (
                <div className="flex items-center justify-between rounded-lg border border-sky-500/35 bg-sky-950/20 px-2.5 py-1.5 text-xs text-sky-200">
                  <span className="font-semibold">{activeServer.duration_summary}</span>
                  <span className="text-[10px] text-zinc-400">{activeServer.server_name}</span>
                </div>
              ) : isDiscreteDuration && activeServer ? (
                <div className="space-y-1.5">
                  <div className="flex flex-wrap gap-1">
                    {activeServer.duration_options.map((sec) => (
                      <button
                        key={sec}
                        type="button"
                        onClick={() => onChangeConfig({ ...config, duration: sec })}
                        className={`rounded-md border px-2 py-1 text-[11px] font-semibold transition ${
                          config.duration === sec
                            ? "border-violet-400 bg-violet-600 text-white"
                            : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-zinc-500 hover:text-white"
                        }`}
                      >
                        {sec}s
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <input
                  type="number"
                  min={durMin}
                  max={durMax}
                  value={config.duration}
                  onChange={(e) => {
                    const v = Math.max(
                      durMin,
                      Math.min(durMax, Math.floor(Number(e.target.value) || durMin)),
                    );
                    onChangeConfig({ ...config, duration: v });
                  }}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs font-semibold text-white focus:border-violet-500 focus:outline-none"
                />
              )}
            </div>

            {/* Resolution */}
            <label className="space-y-1 text-[11px]">
              <span className="font-medium text-zinc-200">Độ phân giải</span>
              <select
                value={
                  availableResolutions.includes(config.resolution)
                    ? config.resolution
                    : availableResolutions[0]
                }
                onChange={(e) =>
                  onChangeConfig({
                    ...config,
                    resolution: e.target.value,
                  })
                }
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-white focus:border-violet-500 focus:outline-none"
              >
                {availableResolutions.map((resVal) => (
                  <option key={resVal} value={resVal}>
                    {RESOLUTION_LABELS[resVal] || resVal}
                  </option>
                ))}
              </select>
            </label>

            {/* Aspect Ratio */}
            <label className="space-y-1 text-[11px]">
              <span className="font-medium text-zinc-200">Tỉ lệ khung hình</span>
              <select
                value={
                  availableAspectRatios.includes(config.aspect_ratio)
                    ? config.aspect_ratio
                    : availableAspectRatios[0]
                }
                onChange={(e) =>
                  onChangeConfig({
                    ...config,
                    aspect_ratio: e.target.value as DopieAspectRatio,
                  })
                }
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-white focus:border-violet-500 focus:outline-none"
              >
                {availableAspectRatios.map((arVal) => (
                  <option key={arVal} value={arVal}>
                    {ASPECT_RATIO_LABELS[arVal] || arVal}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {/* Extra Toggles + Save Default */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5 text-[11px] text-zinc-300">
            <div className="flex flex-wrap items-center gap-3">
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={pauseBeforeGenerate}
                  onChange={(e) => onChangePauseBeforeGenerate(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 accent-violet-500"
                />
                <span>Dừng duyệt/sửa Prompt trước khi tạo video</span>
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={config.show_ripper_window}
                  onChange={(e) =>
                    onChangeConfig({ ...config, show_ripper_window: e.target.checked })
                  }
                  className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 accent-sky-500"
                />
                <span className="text-zinc-400">Hiện cửa sổ TTD khi rip</span>
              </label>
            </div>
            <button
              type="button"
              disabled={saveSettingsMutation.isPending}
              onClick={saveDefaultsToBackend}
              className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-800 hover:text-white"
            >
              Lưu mặc định
            </button>
          </div>

          {/* Live Cost Estimate Box */}
          {hasDopieKey && (
            <div
              className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-[11px] ${
                estimate?.sufficient_balance === false
                  ? "border-rose-500/50 bg-rose-500/10 text-rose-200"
                  : "border-indigo-500/30 bg-indigo-950/25 text-indigo-100"
              }`}
            >
              <div className="flex items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 shrink-0 text-violet-300" />
                {estimateQuery.isLoading ? (
                  <span className="text-zinc-400">Đang ước tính chi phí Dopie Muse 2...</span>
                ) : estimate ? (
                  <span>
                    Ước tính
                    {estimate.server_id ? ` (${estimate.server_id.toUpperCase()})` : ""}:{" "}
                    <strong>{formatMoney(estimate.cost_per_video, estimate.currency)}</strong>/video ×{" "}
                    <strong>
                      {effectiveReels} Reels × {config.videos_per_prompt}
                    </strong>{" "}
                    ={" "}
                    <strong className="text-amber-300">
                      {formatMoney(estimate.total_estimated_cost, estimate.currency)}
                    </strong>
                    {estimate.sufficient_balance === false && (
                      <span className="ml-1.5 font-semibold text-rose-300">
                        (Số dư không đủ!)
                      </span>
                    )}
                  </span>
                ) : (
                  <span className="text-zinc-400">
                    Sẵn sàng tạo {effectiveReels * config.videos_per_prompt} video Muse 2 (
                    {activeServer ? activeServer.server_name : "Auto"}, {config.resolution},{" "}
                    {config.aspect_ratio}, {config.duration}s)
                  </span>
                )}
              </div>
              {estimate && estimate.discount_percent > 0 && (
                <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                  Giảm {estimate.discount_percent}%
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
