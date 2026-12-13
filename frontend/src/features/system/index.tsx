import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Cpu,
  Download,
  Eye,
  EyeOff,
  FileText,
  FolderOpen,
  Gauge,
  Globe,
  HardDrive,
  Info,
  KeyRound,
  Loader2,
  MemoryStick,
  MonitorCheck,
  Pencil,
  RefreshCw,
  Save,
  Settings,
  Sliders,
  Sparkles,
  Trash2,
  Zap,
} from "lucide-react";
import { APP_BRAND_NAME } from "../../shared/brand";
import { formatFileSize } from "../../shared/components/media";
import type { UpdaterStatus } from "../../shared/types/desktop";
import { fetchAutoPostSettings, updateAutoPostSettings } from "../autopost/api";
import {
  connectCmsMetadata,
  fetchStoryConfig,
  updateStoryConfig,
} from "../media/components/story/api";
import {
  CMS_PROVIDER_OPTIONS,
  formatCmsTargetBadge,
  isStoryCmsConfigured,
  type CmsProvider,
  type CmsPublishStatus,
  type CmsStudioChapterMode,
  type CmsTargetSite,
} from "../media/components/story/types";
import { clearSystemCache, fetchSystemSettings, updateSystemSettings } from "./api";
import { StorageLocationModal } from "./components/StorageLocationModal";

export interface SystemOverviewUpdaterProps {
  status: UpdaterStatus;
  isDesktopAvailable: boolean;
  checkForUpdates: () => Promise<UpdaterStatus>;
  downloadUpdate: (autoInstallAfterDownload?: boolean) => Promise<boolean>;
  quitAndInstall: () => Promise<boolean>;
}

interface SystemOverviewProps {
  updater?: SystemOverviewUpdaterProps;
}

export function SystemOverview({ updater }: SystemOverviewProps) {
  const queryClient = useQueryClient();
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [showStorageModal, setShowStorageModal] = useState(false);

  const settingsQuery = useQuery({
    queryKey: ["system-settings"],
    queryFn: fetchSystemSettings,
  });

  const autopostQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
  });

  const storyConfigQuery = useQuery({
    queryKey: ["story-config"],
    queryFn: fetchStoryConfig,
  });

  // Performance form state
  const [concurrentJobs, setConcurrentJobs] = useState<number>(2);
  const [useNvenc, setUseNvenc] = useState<boolean>(true);
  const [whisperModel, setWhisperModel] = useState<"base.en" | "small.en">("small.en");
  const [perfDirty, setPerfDirty] = useState(false);

  // Operational Auto Post defaults form state
  const [cooldownHours, setCooldownHours] = useState<number>(24);
  const [delayMin, setDelayMin] = useState<number>(15);
  const [delayMax, setDelayMax] = useState<number>(45);
  const [hourlyCap, setHourlyCap] = useState<number>(6);
  const [commentPrefix, setCommentPrefix] = useState<string>("Đọc tiếp tại đây: ");
  const [opDirty, setOpDirty] = useState(false);

  // CMS story publishing config state
  const [cmsProvider, setCmsProvider] = useState<CmsProvider>("feji");
  const [cmsApiBaseUrl, setCmsApiBaseUrl] = useState<string>("");
  const [cmsWebsiteDomain, setCmsWebsiteDomain] = useState<string>("");
  const [cmsApiTokenInput, setCmsApiTokenInput] = useState<string>("");
  const [cmsEditingToken, setCmsEditingToken] = useState<boolean>(false);
  const [cmsShowToken, setCmsShowToken] = useState<boolean>(false);
  const [cmsClearToken, setCmsClearToken] = useState<boolean>(false);
  const [cmsLoginEmail, setCmsLoginEmail] = useState<string>("");
  const [cmsPasswordInput, setCmsPasswordInput] = useState<string>("");
  const [cmsEditingPassword, setCmsEditingPassword] = useState<boolean>(false);
  const [cmsShowPassword, setCmsShowPassword] = useState<boolean>(false);
  const [cmsClearPassword, setCmsClearPassword] = useState<boolean>(false);
  const [cmsTargetSiteId, setCmsTargetSiteId] = useState<string>("");
  const [cmsPublishStatus, setCmsPublishStatus] = useState<CmsPublishStatus>("published");
  const [cmsChapterMode, setCmsChapterMode] = useState<CmsStudioChapterMode>("per_chapter_linked");
  const [cmsSites, setCmsSites] = useState<CmsTargetSite[]>([]);
  const [cmsDirty, setCmsDirty] = useState<boolean>(false);

  useEffect(() => {
    const d = settingsQuery.data;
    if (d && !perfDirty) {
      setConcurrentJobs(d.max_concurrent_video_jobs);
      setUseNvenc(d.use_nvenc);
      setWhisperModel(d.whisper_model_default === "base.en" ? "base.en" : "small.en");
    }
  }, [settingsQuery.data, perfDirty]);

  useEffect(() => {
    const a = autopostQuery.data;
    if (a && !opDirty) {
      setCooldownHours(a.default_cooldown_hours);
      setDelayMin(a.delay_min_seconds);
      setDelayMax(a.delay_max_seconds);
      setHourlyCap(a.max_posts_per_token_per_hour);
      setCommentPrefix(a.default_comment_prefix);
    }
  }, [autopostQuery.data, opDirty]);

  useEffect(() => {
    const c = storyConfigQuery.data;
    if (c && !cmsDirty) {
      setCmsProvider(c.cms_provider ?? "feji");
      setCmsApiBaseUrl(c.api_base_url);
      setCmsWebsiteDomain(c.website_domain ?? "");
      setCmsEditingToken(!c.has_api_token);
      setCmsLoginEmail(c.cms_login_email ?? "");
      setCmsEditingPassword(!c.has_cms_password);
      setCmsTargetSiteId(c.cms_target_site_id ?? "");
      setCmsPublishStatus(c.cms_publish_status ?? "published");
      setCmsChapterMode(c.cms_studio_chapter_mode ?? "per_chapter_linked");
    }
  }, [storyConfigQuery.data, cmsDirty]);

  const savePerfMutation = useMutation({
    mutationFn: () =>
      updateSystemSettings({
        max_concurrent_video_jobs: concurrentJobs,
        use_nvenc: useNvenc,
        whisper_model_default: whisperModel,
      }),
    onSuccess: (updated) => {
      setPerfDirty(false);
      queryClient.setQueryData(["system-settings"], updated);
      void queryClient.invalidateQueries({ queryKey: ["studio-settings"] });
      setBanner({
        tone: "ok",
        text: `Đã lưu cài đặt hiệu năng (${updated.max_concurrent_video_jobs} luồng xử lý video).`,
      });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const saveOpMutation = useMutation({
    mutationFn: () =>
      updateAutoPostSettings({
        default_cooldown_hours: Math.max(0, Math.round(cooldownHours)),
        delay_min_seconds: Math.max(0, Math.round(delayMin)),
        delay_max_seconds: Math.max(Math.round(delayMin), Math.round(delayMax)),
        max_posts_per_token_per_hour: Math.max(1, Math.round(hourlyCap)),
        default_comment_prefix: commentPrefix,
      }),
    onSuccess: (updated) => {
      setOpDirty(false);
      queryClient.setQueryData(["autopost-settings"], updated);
      setBanner({
        tone: "ok",
        text: "Đã lưu cài đặt mặc định đăng bài & đồng bộ sang tab Auto Post.",
      });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const clearCacheMutation = useMutation({
    mutationFn: clearSystemCache,
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: ["system-settings"] });
      setBanner({ tone: "ok", text: res.message });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const buildCmsUpdatePayload = () => ({
    cms_provider: cmsProvider,
    api_base_url: cmsApiBaseUrl.trim(),
    website_domain: cmsWebsiteDomain.trim() || null,
    api_token: cmsClearToken ? undefined : cmsApiTokenInput.trim() || undefined,
    clear_api_token: cmsClearToken || undefined,
    cms_login_email: cmsLoginEmail.trim() || null,
    cms_password: cmsClearPassword ? undefined : cmsPasswordInput.trim() || undefined,
    clear_cms_password: cmsClearPassword || undefined,
    cms_target_site_id: cmsTargetSiteId.trim() || null,
    cms_publish_status: cmsPublishStatus,
    cms_studio_chapter_mode: cmsChapterMode,
  });

  const saveCmsMutation = useMutation({
    mutationFn: () => updateStoryConfig(buildCmsUpdatePayload()),
    onSuccess: (updated) => {
      setCmsDirty(false);
      setCmsApiTokenInput("");
      setCmsClearToken(false);
      setCmsEditingToken(!updated.has_api_token);
      setCmsPasswordInput("");
      setCmsClearPassword(false);
      setCmsEditingPassword(!updated.has_cms_password);
      queryClient.setQueryData(["story-config"], updated);
      setBanner({
        tone: "ok",
        text: `Đã lưu cấu hình CMS (${formatCmsTargetBadge(updated)}).`,
      });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const testCmsConnectMutation = useMutation({
    mutationFn: async () => {
      const saved = await updateStoryConfig(buildCmsUpdatePayload());
      queryClient.setQueryData(["story-config"], saved);
      return connectCmsMetadata();
    },
    onSuccess: (meta) => {
      setCmsDirty(false);
      setCmsPasswordInput("");
      setCmsEditingPassword(false);
      if (meta.sites?.length) {
        setCmsSites(meta.sites);
        const chosen = meta.selected_site_id || cmsTargetSiteId || meta.sites[0].id;
        setCmsTargetSiteId(chosen);
        const matched = meta.sites.find((s) => s.id === chosen);
        if (matched?.domain) setCmsWebsiteDomain(matched.domain);
      }
      void queryClient.invalidateQueries({ queryKey: ["story-config"] });
      setBanner({
        tone: "ok",
        text:
          cmsProvider === "ttc_studio"
            ? `Kết nối TTC Studio OK: tải được ${meta.sites.length} website con.`
            : `Kết nối CMS OK: tải được ${meta.categories.length} danh mục.`,
      });
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const handleCmsProviderSwitch = (next: CmsProvider) => {
    setCmsProvider(next);
    setCmsDirty(true);
    const knownDefaults = CMS_PROVIDER_OPTIONS.map((o) => o.defaultUrl);
    const trimmed = cmsApiBaseUrl.trim();
    const nextDef = CMS_PROVIDER_OPTIONS.find((o) => o.id === next)?.defaultUrl ?? "";
    if (!trimmed || knownDefaults.some((d) => trimmed === d || trimmed === d.replace(/\/api$/, ""))) {
      setCmsApiBaseUrl(nextDef);
      if (next === "ttc_cms") setCmsWebsiteDomain("vmstoryav.teasy.live");
      else if (next === "feji") setCmsWebsiteDomain("vmteasyaz.feji.io");
      else if (next === "ttc_studio") setCmsWebsiteDomain("");
    }
  };

  const openFolder = async (folderPath: string | undefined, label: string) => {
    if (!folderPath) return;
    if (window.desktopApi?.openLocalFolder) {
      await window.desktopApi.openLocalFolder(folderPath);
      return;
    }
    if (window.desktopApi?.revealInExplorer) {
      await window.desktopApi.revealInExplorer(folderPath);
      return;
    }
    await navigator.clipboard.writeText(folderPath);
    setBanner({ tone: "ok", text: `Đã sao chép đường dẫn ${label}: ${folderPath}` });
  };

  const data = settingsQuery.data;
  const hw = data?.hardware;
  const storage = data?.storage;
  const threadChoices = Array.from(
    { length: hw?.max_allowed_concurrent_jobs ?? 8 },
    (_v, i) => i + 1,
  );

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-semibold tracking-tight text-white">
            <Settings className="h-6 w-6 text-indigo-400" />
            Cài đặt {APP_BRAND_NAME}
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Tinh chỉnh số luồng xử lý video theo cấu hình máy, dọn dẹp dung lượng ổ cứng và thiết lập thông số vận hành mặc định.
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            void settingsQuery.refetch();
            void autopostQuery.refetch();
          }}
          disabled={settingsQuery.isFetching}
          className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${settingsQuery.isFetching ? "animate-spin" : ""}`} />
          Kiểm tra lại cấu hình
        </button>
      </div>

      {/* Status Banner */}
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
            className="text-xs opacity-75 hover:opacity-100"
          >
            Đóng
          </button>
        </div>
      )}

      {settingsQuery.isError && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200">
          Không kết nối được tới dịch vụ xử lý cục bộ. Vui lòng chờ giây lát hoặc khởi động lại ứng dụng.
        </div>
      )}

      {/* Section 1: Performance & Video Concurrency */}
      <section className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Gauge className="h-4 w-4 text-indigo-400" />
              Hiệu năng &amp; Xử lý Video
            </h2>
            <p className="mt-1 text-xs text-zinc-400">
              Phần cứng máy tính được quét tự động để gợi ý số luồng render video mượt mà và an toàn nhất.
            </p>
          </div>
          {hw && (
            <button
              type="button"
              onClick={() => {
                setConcurrentJobs(hw.recommended_concurrent_jobs);
                setUseNvenc(hw.nvenc_available);
                setPerfDirty(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 transition hover:bg-indigo-500/25"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Áp dụng đề xuất ({hw.recommended_concurrent_jobs} luồng)
            </button>
          )}
        </div>

        {/* Hardware Summary Cards */}
        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <Cpu className="h-3.5 w-3.5 text-sky-400" />
              Vi xử lý (CPU)
            </div>
            <div className="mt-1.5 text-base font-semibold text-white">
              {hw ? `${hw.cpu_cores} luồng` : "..."}
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <MemoryStick className="h-3.5 w-3.5 text-emerald-400" />
              Bộ nhớ RAM
            </div>
            <div className="mt-1.5 text-base font-semibold text-white">
              {hw ? `${hw.ram_total_gb} GB` : "..."}
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <MonitorCheck className="h-3.5 w-3.5 text-fuchsia-400" />
              Card đồ họa (GPU)
            </div>
            <div className="mt-1.5 truncate text-sm font-semibold text-white" title={hw?.gpu_name ?? ""}>
              {hw?.gpu_name ? hw.gpu_name : "Đồ họa tích hợp / CPU"}
            </div>
            <div className="mt-0.5 text-[11px] text-zinc-500">
              {hw?.gpu_vram_gb ? `${hw.gpu_vram_gb} GB VRAM` : "Không phát hiện GPU NVIDIA"}
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              Tăng tốc GPU (NVENC)
            </div>
            <div className="mt-1.5 flex items-center gap-1.5 text-sm font-semibold">
              {hw?.nvenc_available ? (
                <span className="text-emerald-300">Hỗ trợ sẵn sàng</span>
              ) : (
                <span className="text-zinc-400">Chạy bằng CPU</span>
              )}
            </div>
          </div>
        </div>

        {/* Hardware Advice Banner */}
        {hw && (
          <div className="mt-4 rounded-xl border border-indigo-500/25 bg-indigo-500/10 px-4 py-3 text-xs leading-relaxed text-indigo-200">
            <span className="font-semibold text-indigo-100">Đề xuất cho máy này: </span>
            {hw.recommendation_reason}
          </div>
        )}

        {/* Concurrent Threads Selector */}
        <div className="mt-5 space-y-4">
          <div>
            <div className="text-xs font-medium text-zinc-200">
              Số luồng xử lý video chạy đồng thời
            </div>
            <p className="mt-0.5 text-[11px] text-zinc-500">
              Khi xuất hàng loạt nhiều video cùng lúc, tăng số luồng sẽ giúp xong nhanh hơn nhưng tốn thêm RAM và GPU.
            </p>
            <div className="mt-2.5 grid gap-2.5 sm:grid-cols-4">
              {threadChoices.map((n) => {
                const isSelected = concurrentJobs === n;
                const isRecommended = hw?.recommended_concurrent_jobs === n;
                const isOverRecommended = hw ? n > hw.recommended_concurrent_jobs : false;
                return (
                  <button
                    key={n}
                    type="button"
                    onClick={() => {
                      setConcurrentJobs(n);
                      setPerfDirty(true);
                    }}
                    className={`flex flex-col items-start rounded-xl border px-3.5 py-3 text-left transition ${
                      isSelected
                        ? isOverRecommended
                          ? "border-amber-500 bg-amber-500/15 text-white ring-1 ring-amber-500/40"
                          : "border-indigo-500 bg-indigo-600/20 text-white ring-1 ring-indigo-500/50"
                        : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="text-sm font-semibold">{n} luồng</span>
                      {isRecommended ? (
                        <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                          Đề xuất
                        </span>
                      ) : isOverRecommended ? (
                        <span className="rounded-full bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                          Cao
                        </span>
                      ) : null}
                    </div>
                    <span className="mt-1 text-[11px] text-zinc-400">
                      {n === 1
                        ? "Êm ái, ít chiếm tài nguyên"
                        : n === 2
                          ? "Cân bằng tốc độ & ổn định"
                          : n <= 4
                            ? "Xử lý nhanh cho máy khỏe"
                            : n <= 6
                              ? "Tốc độ cao (tốn thêm RAM/GPU)"
                              : "Tối đa công suất (cần máy khỏe / Kiểu 2)"}
                    </span>
                  </button>
                );
              })}
            </div>
            {hw && concurrentJobs > hw.recommended_concurrent_jobs && (
              <div className="mt-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3.5 py-2 text-[11px] text-amber-200">
                Đang chọn <strong>{concurrentJobs} luồng</strong> (cao hơn mức đề xuất{" "}
                <strong>{hw.recommended_concurrent_jobs} luồng</strong> của cấu hình máy). Phù hợp khi chạy nhiều tác vụ mạng (Kiểu 2) hoặc máy có GPU/RAM lớn; nếu render bị chậm hãy hạ về mức đề xuất.
              </div>
            )}
          </div>

          <div className="grid gap-4 pt-1 md:grid-cols-2">
            {/* GPU NVENC Toggle */}
            <label className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
              <div>
                <div className="text-xs font-medium text-white">
                  Bật tăng tốc xuất video bằng GPU (NVENC)
                </div>
                <div className="mt-0.5 text-[11px] text-zinc-500">
                  {hw?.nvenc_available
                    ? "Giúp xuất video nhanh gấp nhiều lần và giảm tải cho CPU."
                    : "Máy hiện tại chưa hỗ trợ NVENC, hệ thống sẽ tự dùng CPU."}
                </div>
              </div>
              <input
                type="checkbox"
                checked={hw?.nvenc_available ? useNvenc : false}
                disabled={!hw?.nvenc_available}
                onChange={(e) => {
                  setUseNvenc(e.target.checked);
                  setPerfDirty(true);
                }}
                className="h-4 w-4 rounded border-zinc-600 bg-zinc-900 text-indigo-600"
              />
            </label>

            {/* Whisper Quality */}
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5">
              <label className="block text-xs font-medium text-white">
                Chất lượng tạo phụ đề tự động mặc định
              </label>
              <select
                value={whisperModel}
                onChange={(e) => {
                  setWhisperModel(e.target.value as "base.en" | "small.en");
                  setPerfDirty(true);
                }}
                className="mt-2 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 focus:border-indigo-500 focus:outline-none"
              >
                <option value="small.en">Chuẩn xác cao (Small — Khuyên dùng)</option>
                <option value="base.en">Tốc độ nhanh (Base — Nhẹ máy hơn)</option>
              </select>
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="button"
              disabled={savePerfMutation.isPending || !data}
              onClick={() => savePerfMutation.mutate()}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-50"
            >
              {savePerfMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Save className="h-3.5 w-3.5" />
              )}
              Lưu cài đặt hiệu năng
            </button>
          </div>
        </div>
      </section>

      {/* Section 2: Storage & Cache */}
      <section className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <HardDrive className="h-4 w-4 text-emerald-400" />
              Lưu trữ Video &amp; Dọn bộ nhớ đệm
            </h2>
            <p className="mt-1 text-xs text-zinc-400">
              Theo dõi dung lượng thư mục video và xóa các ảnh xem trước tạm thời để giải phóng ổ cứng.
            </p>
          </div>
        </div>

        <div className="mt-4 space-y-4">
          {/* Disk Bar */}
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-zinc-200">
                  Dung lượng ổ đĩa chứa kho Content &amp; Video
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    storage?.is_custom_media_dir
                      ? "border border-emerald-500/35 bg-emerald-500/15 text-emerald-300"
                      : "border border-zinc-700 bg-zinc-800 text-zinc-300"
                  }`}
                >
                  {storage?.is_custom_media_dir ? "Thư mục tùy chỉnh" : "Mặc định"}
                </span>
              </div>
              <span className="text-zinc-400">
                Còn trống <strong className="text-emerald-300">{storage?.disk_free_gb ?? 0} GB</strong> /{" "}
                {storage?.disk_total_gb ?? 0} GB ({storage?.disk_used_percent ?? 0}% đã dùng)
              </span>
            </div>
            <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
              <div
                className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-emerald-500 transition-all"
                style={{ width: `${Math.min(100, Math.max(2, storage?.disk_used_percent ?? 0))}%` }}
              />
            </div>
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0 flex-1 truncate text-[11px] text-zinc-400" title={storage?.media_dir ?? ""}>
                Thư mục lưu: <span className="font-mono text-zinc-300">{storage?.media_dir ?? "..."}</span>
              </div>
              <button
                type="button"
                onClick={() => setShowStorageModal(true)}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 transition hover:bg-emerald-500/25"
              >
                <Pencil className="h-3 w-3" />
                Đổi thư mục lưu
              </button>
            </div>
            {storage?.custom_media_dir_unavailable && storage.configured_custom_media_dir && (
              <div className="mt-2.5 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
                Thư mục tùy chỉnh trước đó (<code>{storage.configured_custom_media_dir}</code>) không truy cập được khi khởi động, hệ thống đang tạm dùng thư mục mặc định.
              </div>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
              <div>
                <div className="text-xs text-zinc-400">Dung lượng kho Video</div>
                <div className="mt-1 text-base font-semibold text-white">
                  {formatFileSize(storage?.media_size_bytes ?? 0)}
                </div>
              </div>
              <button
                type="button"
                onClick={() => void openFolder(storage?.media_dir, "thư mục Video")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
              >
                <FolderOpen className="h-3.5 w-3.5 text-amber-400" />
                Mở thư mục Video
              </button>
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
              <div>
                <div className="text-xs text-zinc-400">Bộ nhớ đệm xem trước (Cache tạm)</div>
                <div className="mt-1 text-base font-semibold text-white">
                  {formatFileSize(storage?.cache_size_bytes ?? 0)}
                </div>
              </div>
              <button
                type="button"
                disabled={clearCacheMutation.isPending}
                onClick={() => clearCacheMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
              >
                {clearCacheMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Trash2 className="h-3.5 w-3.5" />
                )}
                Dọn bộ nhớ đệm tạm
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Section 3: Quick Operational Defaults */}
      <section className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <h2 className="flex items-center gap-2 text-base font-semibold text-white">
          <Sliders className="h-4 w-4 text-sky-400" />
          Thông số vận hành mặc định (Auto Post)
        </h2>
        <p className="mt-1 text-xs text-zinc-400">
          Áp dụng làm giá trị mặc định khi bạn tạo chiến dịch đăng bài tự động mới.
        </p>

        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block space-y-1.5">
            <span className="text-xs text-zinc-300">Giãn cách đăng lại cùng Page (giờ)</span>
            <input
              type="number"
              min={0}
              max={720}
              value={cooldownHours}
              onChange={(e) => {
                setCooldownHours(Number(e.target.value));
                setOpDirty(true);
              }}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs text-zinc-300">Nghỉ giữa mỗi bài — Tối thiểu (giây)</span>
            <input
              type="number"
              min={0}
              max={3600}
              value={delayMin}
              onChange={(e) => {
                setDelayMin(Number(e.target.value));
                setOpDirty(true);
              }}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs text-zinc-300">Nghỉ giữa mỗi bài — Tối đa (giây)</span>
            <input
              type="number"
              min={0}
              max={3600}
              value={delayMax}
              onChange={(e) => {
                setDelayMax(Number(e.target.value));
                setOpDirty(true);
              }}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs text-zinc-300">Giới hạn bài/giờ mỗi Token</span>
            <input
              type="number"
              min={1}
              max={100}
              value={hourlyCap}
              onChange={(e) => {
                setHourlyCap(Number(e.target.value));
                setOpDirty(true);
              }}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-4 flex flex-wrap items-end justify-between gap-3">
          <label className="min-w-[260px] flex-1 space-y-1.5">
            <span className="text-xs text-zinc-300">Tiền tố bình luận kèm Link Chương 1</span>
            <input
              type="text"
              value={commentPrefix}
              onChange={(e) => {
                setCommentPrefix(e.target.value);
                setOpDirty(true);
              }}
              placeholder="VD: Đọc tiếp tại đây: "
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <button
            type="button"
            disabled={saveOpMutation.isPending || autopostQuery.isLoading}
            onClick={() => saveOpMutation.mutate()}
            className="inline-flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/15 px-4 py-2 text-xs font-medium text-sky-200 transition hover:bg-sky-500/25 disabled:opacity-50"
          >
            {saveOpMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            Lưu cài đặt đăng bài
          </button>
        </div>
      </section>

      {/* Section 3b: Multi-CMS Configuration */}
      <section className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <KeyRound className="h-4 w-4 text-emerald-400" />
              Cấu hình Site CMS đăng truyện &amp; Xác thực
            </h2>
            <p className="mt-1 text-xs text-zinc-400">
              Chọn hệ thống CMS đích (API Feji, Site con TTC CMS /admin hoặc Cổng TTC Studio) — áp dụng cho cả Cào tay và Auto Reels.
            </p>
          </div>
          {isStoryCmsConfigured(storyConfigQuery.data) ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 font-mono text-xs font-semibold text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {formatCmsTargetBadge(storyConfigQuery.data)}
              {storyConfigQuery.data?.cms_provider === "feji" && storyConfigQuery.data.masked_api_token
                ? ` · Token: ${storyConfigQuery.data.masked_api_token}`
                : ""}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-300">
              Chưa hoàn tất thông tin kết nối CMS
            </span>
          )}
        </div>

        {/* 3 Provider Selector Cards with site notes */}
        <div className="mt-4 grid gap-2.5 sm:grid-cols-3">
          {CMS_PROVIDER_OPTIONS.map((opt) => {
            const active = cmsProvider === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => handleCmsProviderSwitch(opt.id)}
                className={`flex flex-col rounded-xl border p-3 text-left transition ${
                  active
                    ? "border-indigo-500 bg-indigo-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <span className="text-xs font-semibold">{opt.label}</span>
                <span className="mt-1 text-[11px] leading-snug text-zinc-400">{opt.siteNote}</span>
              </button>
            );
          })}
        </div>

        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="block space-y-1.5">
            <span className="text-xs text-zinc-300">
              {cmsProvider === "feji"
                ? "CMS API Base URL"
                : cmsProvider === "ttc_studio"
                  ? "URL Cổng TTC Studio"
                  : "URL Site TTC CMS"}
            </span>
            <input
              type="url"
              value={cmsApiBaseUrl}
              onChange={(e) => {
                setCmsApiBaseUrl(e.target.value);
                setCmsDirty(true);
              }}
              placeholder={CMS_PROVIDER_OPTIONS.find((o) => o.id === cmsProvider)?.defaultUrl}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="flex items-center gap-1.5 text-xs text-zinc-300">
              <Globe className="h-3.5 w-3.5 text-zinc-400" />
              {cmsProvider === "ttc_studio"
                ? "Domain Website đích (zaply.live)"
                : "Site CMS đích (Website Domain)"}
            </span>
            <input
              type="text"
              value={cmsWebsiteDomain}
              onChange={(e) => {
                setCmsWebsiteDomain(e.target.value);
                setCmsDirty(true);
              }}
              placeholder={
                cmsProvider === "ttc_cms"
                  ? "vmstoryav.teasy.live"
                  : cmsProvider === "ttc_studio"
                    ? "dailydramaca.zaply.live"
                    : "vmteasyaz.feji.io"
              }
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
            />
          </label>
        </div>

        {cmsProvider === "feji" ? (
        <div className="mt-4 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs font-medium text-zinc-200">
              CMS API Token{" "}
              {storyConfigQuery.data?.has_api_token && storyConfigQuery.data.masked_api_token && (
                <span className="ml-1 font-mono text-emerald-300">
                  (Đã lưu: {storyConfigQuery.data.masked_api_token})
                </span>
              )}
            </div>
            {storyConfigQuery.data?.has_api_token && !cmsClearToken && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setCmsEditingToken((prev) => !prev);
                    setCmsDirty(true);
                    if (cmsEditingToken) setCmsApiTokenInput("");
                  }}
                  className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <Pencil className="h-3 w-3" />
                  {cmsEditingToken ? "Đóng ô nhập" : "Chỉnh sửa"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setCmsClearToken(true);
                    setCmsEditingToken(false);
                    setCmsApiTokenInput("");
                    setCmsDirty(true);
                  }}
                  className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
                >
                  <Trash2 className="h-3 w-3" />
                  Xóa token
                </button>
              </div>
            )}
          </div>

          {cmsClearToken ? (
            <div className="mt-3 flex items-center justify-between rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
              <span>CMS API Token hiện tại sẽ bị xóa khi bấm Lưu cấu hình CMS.</span>
              <button
                type="button"
                onClick={() => {
                  setCmsClearToken(false);
                  setCmsDirty(true);
                }}
                className="font-medium text-amber-100 underline hover:text-white"
              >
                Hoàn tác
              </button>
            </div>
          ) : cmsEditingToken ? (
            <div className="mt-3 flex items-center gap-2">
              <input
                type={cmsShowToken ? "text" : "password"}
                value={cmsApiTokenInput}
                onChange={(e) => {
                  setCmsApiTokenInput(e.target.value);
                  setCmsDirty(true);
                }}
                placeholder={
                  storyConfigQuery.data?.has_api_token
                    ? "Nhập CMS API Token mới để thay thế token cũ..."
                    : "Dán Bearer CMS API Token..."
                }
                className="w-full rounded-lg border border-indigo-500/60 bg-zinc-900 px-3 py-2 font-mono text-xs text-white focus:border-indigo-400 focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setCmsShowToken((prev) => !prev)}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-700"
              >
                {cmsShowToken ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                {cmsShowToken ? "Ẩn" : "Hiện"}
              </button>
            </div>
          ) : (
            <div className="mt-2.5 flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-2 font-mono text-xs text-zinc-300">
              <span>{storyConfigQuery.data?.masked_api_token || "Chưa có token"}</span>
              <span className="font-sans text-[11px] text-zinc-500">
                Bấm “Chỉnh sửa” để thay đổi token
              </span>
            </div>
          )}
        </div>
        ) : (
          <div className="mt-4 space-y-4 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block space-y-1.5">
                <span className="text-xs text-zinc-300">
                  Email đăng nhập {cmsProvider === "ttc_studio" ? "TTC Studio" : "TTC CMS (/admin)"}
                </span>
                <input
                  type="email"
                  value={cmsLoginEmail}
                  onChange={(e) => {
                    setCmsLoginEmail(e.target.value);
                    setCmsDirty(true);
                  }}
                  placeholder={
                    cmsProvider === "ttc_studio"
                      ? "nghiep6688@ttcnetwork.site"
                      : "vinhmai@teasy.live"
                  }
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs text-zinc-300">
                    Mật khẩu{" "}
                    {storyConfigQuery.data?.has_cms_password && storyConfigQuery.data.masked_cms_password && (
                      <span className="ml-1 font-mono text-emerald-300">
                        (Đã lưu: {storyConfigQuery.data.masked_cms_password})
                      </span>
                    )}
                  </span>
                  {storyConfigQuery.data?.has_cms_password && !cmsClearPassword && (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setCmsEditingPassword((p) => !p);
                          setCmsDirty(true);
                          if (cmsEditingPassword) setCmsPasswordInput("");
                        }}
                        className="inline-flex items-center gap-1 rounded border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 text-[11px] text-indigo-200 hover:bg-indigo-500/25"
                      >
                        <Pencil className="h-3 w-3" />
                        {cmsEditingPassword ? "Đóng" : "Chỉnh sửa"}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setCmsClearPassword(true);
                          setCmsEditingPassword(false);
                          setCmsPasswordInput("");
                          setCmsDirty(true);
                        }}
                        className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-500/20"
                      >
                        <Trash2 className="h-3 w-3" />
                        Xóa
                      </button>
                    </div>
                  )}
                </div>

                {cmsClearPassword ? (
                  <div className="mt-1.5 flex items-center justify-between rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                    <span>Mật khẩu sẽ bị xóa khi bấm Lưu.</span>
                    <button
                      type="button"
                      onClick={() => setCmsClearPassword(false)}
                      className="underline"
                    >
                      Hoàn tác
                    </button>
                  </div>
                ) : cmsEditingPassword ? (
                  <div className="mt-1.5 flex items-center gap-2">
                    <input
                      type={cmsShowPassword ? "text" : "password"}
                      value={cmsPasswordInput}
                      onChange={(e) => {
                        setCmsPasswordInput(e.target.value);
                        setCmsDirty(true);
                      }}
                      placeholder="Nhập mật khẩu..."
                      className="w-full rounded-lg border border-indigo-500/60 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-400 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setCmsShowPassword((p) => !p)}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-2 text-xs text-zinc-200 hover:bg-zinc-700"
                    >
                      {cmsShowPassword ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      {cmsShowPassword ? "Ẩn" : "Hiện"}
                    </button>
                  </div>
                ) : (
                  <div className="mt-1.5 rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-2 font-mono text-xs text-zinc-300">
                    {storyConfigQuery.data?.masked_cms_password || "Chưa lưu mật khẩu"}
                  </div>
                )}
              </div>
            </div>

            {cmsProvider === "ttc_studio" && (
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block space-y-1.5">
                  <span className="text-xs text-zinc-300">Website đích trên TTC Studio</span>
                  {cmsSites.length > 0 ? (
                    <select
                      value={cmsTargetSiteId}
                      onChange={(e) => {
                        const id = e.target.value;
                        setCmsTargetSiteId(id);
                        setCmsDirty(true);
                        const m = cmsSites.find((s) => s.id === id);
                        if (m?.domain) setCmsWebsiteDomain(m.domain);
                      }}
                      className="w-full rounded-lg border border-indigo-500/50 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-400 focus:outline-none"
                    >
                      {cmsSites.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={cmsTargetSiteId}
                      onChange={(e) => {
                        setCmsTargetSiteId(e.target.value);
                        setCmsDirty(true);
                      }}
                      placeholder="VD: 34 (bấm Kết nối để tải danh sách site)"
                      className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                    />
                  )}
                </label>

                <label className="block space-y-1.5">
                  <span className="text-xs text-zinc-300">Chế độ đăng chương (TTC Studio)</span>
                  <select
                    value={cmsChapterMode}
                    onChange={(e) => {
                      setCmsChapterMode(e.target.value as CmsStudioChapterMode);
                      setCmsDirty(true);
                    }}
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                  >
                    <option value="per_chapter_linked">1 bài / 1 chương + Tự nối Chapter Links</option>
                    <option value="single_post">Gộp 1 bài duy nhất</option>
                  </select>
                </label>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-xs text-zinc-300">
                <span>Trạng thái khi đăng:</span>
                <select
                  value={cmsPublishStatus}
                  onChange={(e) => {
                    setCmsPublishStatus(e.target.value as CmsPublishStatus);
                    setCmsDirty(true);
                  }}
                  className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                >
                  <option value="published">PUBLISHED — Công khai &amp; lấy link ngay</option>
                  <option value="draft">DRAFT — Lưu nháp</option>
                </select>
              </label>

              <button
                type="button"
                disabled={testCmsConnectMutation.isPending || !cmsApiBaseUrl.trim()}
                onClick={() => testCmsConnectMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${testCmsConnectMutation.isPending ? "animate-spin" : ""}`}
                />
                {cmsProvider === "ttc_studio"
                  ? "Lưu & Tải danh sách Website"
                  : "Lưu & Kiểm tra đăng nhập"}
              </button>
            </div>
          </div>
        )}

        <div className="mt-4 flex justify-end">
          <button
            type="button"
            disabled={saveCmsMutation.isPending || storyConfigQuery.isLoading || !cmsApiBaseUrl.trim()}
            onClick={() => saveCmsMutation.mutate()}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white transition hover:bg-emerald-500 disabled:opacity-50"
          >
            {saveCmsMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            Lưu cấu hình CMS
          </button>
        </div>
      </section>

      {/* Section 4: App Info, Auto Update & Support */}
      <section className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Info className="h-4 w-4 text-zinc-400" />
              Thông tin ứng dụng &amp; Cập nhật
            </h2>
            <div className="flex flex-wrap items-center gap-3 pt-1 text-xs text-zinc-400">
              <span>
                Phiên bản: <strong className="text-white">{updater?.status.currentVersion ?? data?.app_version ?? "1.0"}</strong>
              </span>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  data?.engine_ready
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                <CheckCircle2 className="h-3 w-3" />
                {data?.engine_ready ? "Bộ xử lý Video sẵn sàng" : "Đang kiểm tra bộ xử lý Video"}
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {updater?.isDesktopAvailable && (
              <>
                {updater.status.phase === "downloaded" ? (
                  <button
                    type="button"
                    onClick={() => void updater.quitAndInstall()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-500"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Cài đặt bản cập nhật mới
                  </button>
                ) : updater.status.phase === "available" ? (
                  <button
                    type="button"
                    onClick={() => void updater.downloadUpdate(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Tải phiên bản {updater.status.availableVersion}
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={
                      updater.status.phase === "checking" || updater.status.phase === "downloading"
                    }
                    onClick={() => void updater.checkForUpdates()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${updater.status.phase === "checking" ? "animate-spin" : ""}`}
                    />
                    {updater.status.phase === "checking"
                      ? "Đang kiểm tra..."
                      : updater.status.phase === "downloading"
                        ? `Đang tải (${Math.round(updater.status.percent)}%)`
                        : updater.status.phase === "not-available"
                          ? "Đang dùng bản mới nhất"
                          : "Kiểm tra cập nhật"}
                  </button>
                )}
              </>
            )}

            <button
              type="button"
              onClick={() => void openFolder(storage?.logs_dir, "thư mục nhật ký")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
            >
              <FileText className="h-3.5 w-3.5 text-zinc-400" />
              Mở thư mục nhật ký (Logs)
            </button>
          </div>
        </div>
      </section>

      <StorageLocationModal
        open={showStorageModal}
        storage={storage}
        onClose={() => setShowStorageModal(false)}
        onUpdated={(res) => {
          setBanner({ tone: "ok", text: res.message });
        }}
      />
    </div>
  );
}
