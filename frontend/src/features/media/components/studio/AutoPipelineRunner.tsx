import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  BookOpen,
  Bot,
  Check,
  CheckCircle2,
  Clapperboard,
  Clock,
  Copy,
  ExternalLink,
  FileSpreadsheet,
  Film,
  Flag,
  FolderDown,
  FolderKanban,
  FolderOpen,
  Link2,
  Link2Off,
  Loader2,
  LogIn,
  MessageSquare,
  Pause,
  PauseCircle,
  Play,
  RefreshCw,
  RotateCcw,
  Settings,
  Sparkles,
  Square,
  Trash2,
  Wand2,
  Wrench,
} from "lucide-react";
import { fetchLicenseStatus } from "../../../license/api";
import { formatLimitLabel, TIER_BADGE_META, type LicenseTier } from "../../../license/types";
import { getBackendBaseUrl } from "../../../../shared/api/client";
import { VideoPreviewModal, type VideoFileItem } from "../../../../shared/components/media";
import {
  classifyErrorForUi,
  looksLikeStoryArticleUrl,
} from "../../../../shared/utils/errorGuidance";
import { fetchContentProjects } from "../../../content/api";
import {
  createStorySiteIssue,
  fetchStoryConfig,
  fetchStorySiteIssues,
} from "../story/api";
import { formatCmsTargetBadge, isStoryCmsConfigured } from "../story/types";
import {
  ReportSiteIssueModal,
  type ReportSiteIssueDefaults,
} from "../story/ReportSiteIssueModal";
import {
  cancelAutoPipelineJob,
  deleteAutoPipelineJob,
  downloadAutoPipelineExcel,
  exportAutoPipelineBundle,
  fetchActiveStudioJob,
  fetchAutoPipelineJobDetail,
  fetchAutoPipelineJobs,
  fetchStudioPresets,
  fetchStudioSettings,
  pauseAutoPipelineJob,
  registerElectronBridge,
  resumeAutoPipelineItem,
  resumeAutoPipelineJob,
  scanAutoPipelineItemComments,
  startAutoPipelineJob,
} from "./api";
import { AiVideoType2Panel } from "./AiVideoType2Panel";
import type {
  AutoAiGenerationVariant,
  AutoPipelineItem,
  AutoPipelineJob,
  DopieMuse2Config,
  StudioPresetItem,
} from "./types";

interface AutoPipelineRunnerProps {
  hasFullFeatures?: boolean;
  onOpenContentTab?: () => void;
  onOpenPresetEditor?: () => void;
  onOpenSiteIssues?: () => void;
  onOpenSettingsTab?: () => void;
  onOpenLicenseTab?: () => void;
}

async function openInApp(url: string, title: string): Promise<void> {
  const cleaned = url.trim();
  if (!cleaned) return;
  if (window.desktopApi) {
    await window.desktopApi.openInAppBrowser(cleaned, {
      title,
      width: 1180,
      height: 820,
    });
  } else {
    window.open(cleaned, "_blank", "noopener,noreferrer");
  }
}

function shortenUrl(url: string, maxLen = 46): string {
  const clean = url.replace(/^https?:\/\//i, "");
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean;
}

export function AutoPipelineRunner({
  hasFullFeatures: hasFullFeaturesProp,
  onOpenContentTab,
  onOpenPresetEditor,
  onOpenSiteIssues,
  onOpenSettingsTab,
  onOpenLicenseTab,
}: AutoPipelineRunnerProps) {
  const queryClient = useQueryClient();
  const [backendBaseUrl, setBackendBaseUrl] = useState("http://127.0.0.1:8766");

  const [reelsText, setReelsText] = useState("");
  const [pipelineMode, setPipelineMode] = useState<"render_with_presets" | "caption_only_wait_video">(
    "render_with_presets",
  );
  const [selectedPresetIds, setSelectedPresetIds] = useState<number[]>([]);
  const [pauseBeforeScrape, setPauseBeforeScrape] = useState(false);
  const [noLinkInCaption, setNoLinkInCaption] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("studio_auto_no_link_in_caption") === "1";
    } catch {
      return false;
    }
  });
  const [translateToEn, setTranslateToEn] = useState(true);
  const [translateTouched, setTranslateTouched] = useState(false);
  const [maxChaptersInput, setMaxChaptersInput] = useState<string>("");
  const [maxChaptersTouched, setMaxChaptersTouched] = useState(false);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [selectedConcurrency, setSelectedConcurrency] = useState<number>(2);
  const [concurrencyTouched, setConcurrencyTouched] = useState(false);
  const [exportingExcel, setExportingExcel] = useState(false);
  const [exportingBundle, setExportingBundle] = useState(false);

  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [storyUrlDrafts, setStoryUrlDrafts] = useState<Record<number, string>>({});
  const [chapterUrlDrafts, setChapterUrlDrafts] = useState<Record<number, string>>({});
  const [aiPromptDrafts, setAiPromptDrafts] = useState<Record<number, string>>({});
  const [expandedCaptions, setExpandedCaptions] = useState<Record<number, boolean>>({});
  const [resumingItemId, setResumingItemId] = useState<number | null>(null);
  const [scanningCommentItemId, setScanningCommentItemId] = useState<number | null>(null);
  const [fbLoggedIn, setFbLoggedIn] = useState<boolean | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [aiVideoEnabled, setAiVideoEnabled] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("studio_auto_type2_ai_video_enabled") === "1";
    } catch {
      return false;
    }
  });
  const [aiPauseBeforeGenerate, setAiPauseBeforeGenerate] = useState<boolean>(false);
  const [aiDopieConfigured, setAiDopieConfigured] = useState<boolean>(false);
  const [aiVideoConfig, setAiVideoConfig] = useState<DopieMuse2Config>({
    model: "auto",
    server_id: "auto",
    resolution: "720p",
    aspect_ratio: "9:16",
    duration: 10,
    videos_per_prompt: 1,
    ripper_mode: "1_part",
    show_ripper_window: false,
  });

  const [previewState, setPreviewState] = useState<{
    videos: VideoFileItem[];
    index: number;
  } | null>(null);
  const [reportDefaults, setReportDefaults] = useState<ReportSiteIssueDefaults | null>(null);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then(setBackendBaseUrl);

    // Register local Electron bridge with backend (supports both dev & packaged mode)
    if (window.desktopApi?.getElectronBridgeInfo) {
      void window.desktopApi.getElectronBridgeInfo().then((info) => {
        if (info?.url && info?.token) {
          void registerElectronBridge(info.url, info.token).catch(() => undefined);
        }
      });
    }

    const refreshFbStatus = () => {
      if (window.desktopApi?.getFacebookSessionStatus) {
        void window.desktopApi
          .getFacebookSessionStatus()
          .then((st) => setFbLoggedIn(Boolean(st.logged_in)))
          .catch(() => undefined);
      }
    };
    refreshFbStatus();
    window.addEventListener("focus", refreshFbStatus);
    return () => window.removeEventListener("focus", refreshFbStatus);
  }, []);

  const storyConfigQuery = useQuery({
    queryKey: ["story-config"],
    queryFn: fetchStoryConfig,
  });

  const siteIssuesSummaryQuery = useQuery({
    queryKey: ["story-site-issues", "summary"],
    queryFn: () => fetchStorySiteIssues({ status: "unfixed" }),
    refetchInterval: 15000,
  });
  const unfixedSiteIssuesCount = siteIssuesSummaryQuery.data?.stats.unfixed ?? 0;

  const quickReportMutation = useMutation({
    mutationFn: createStorySiteIssue,
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ["story-site-issues"] });
      setBanner({
        tone: "ok",
        text: `Đã gửi báo cáo lỗi lên Google Sheets cho site '${created.domain}'.`,
      });
    },
    onError: (err: Error) => {
      setBanner({
        tone: "error",
        text: err.message || "Không gửi được báo cáo lỗi lên Google Sheets.",
      });
    },
  });

  useEffect(() => {
    if (storyConfigQuery.data) {
      if (!translateTouched) {
        setTranslateToEn(storyConfigQuery.data.auto_translate_en);
      }
      if (!maxChaptersTouched) {
        setMaxChaptersInput(
          storyConfigQuery.data.default_max_chapters
            ? String(storyConfigQuery.data.default_max_chapters)
            : "",
        );
      }
    }
  }, [storyConfigQuery.data, translateTouched, maxChaptersTouched]);

  const projectsQuery = useQuery({
    queryKey: ["content-projects"],
    queryFn: fetchContentProjects,
  });
  const projects = projectsQuery.data ?? [];

  const presetsQuery = useQuery({
    queryKey: ["studio-presets"],
    queryFn: fetchStudioPresets,
  });

  const studioSettingsQuery = useQuery({
    queryKey: ["studio-settings"],
    queryFn: fetchStudioSettings,
  });
  const licenseQuery = useQuery({
    queryKey: ["license-status"],
    queryFn: () => fetchLicenseStatus(false),
    staleTime: 20_000,
  });
  const licEnt = licenseQuery.data?.entitlements ?? null;
  const licUsage = licenseQuery.data?.usage_today ?? null;
  const licTier = (licenseQuery.data?.tier as LicenseTier) || "studio";
  const showPipelineType2 =
    hasFullFeaturesProp ??
    Boolean(
      licenseQuery.data?.is_unlocked &&
        (licenseQuery.data?.full_features_enabled ??
          (licenseQuery.data?.tier === "studio" &&
            Boolean(licenseQuery.data?.entitlements?.allow_full_features))),
    );
  const maxAllowedConcurrency = licEnt?.max_concurrency ?? 8;

  useEffect(() => {
    if (!showPipelineType2 && pipelineMode === "caption_only_wait_video") {
      setPipelineMode("render_with_presets");
    }
  }, [showPipelineType2, pipelineMode]);
  const configuredConcurrency = Math.min(
    studioSettingsQuery.data?.max_concurrent_video_jobs ?? 2,
    maxAllowedConcurrency,
  );

  useEffect(() => {
    if (studioSettingsQuery.data && !concurrencyTouched) {
      setSelectedConcurrency(configuredConcurrency);
    } else if (selectedConcurrency > maxAllowedConcurrency) {
      setSelectedConcurrency(maxAllowedConcurrency);
    }
  }, [studioSettingsQuery.data, concurrencyTouched, configuredConcurrency, maxAllowedConcurrency, selectedConcurrency]);

  const jobsQuery = useQuery({
    queryKey: ["studio-auto-jobs"],
    queryFn: () => fetchAutoPipelineJobs(20),
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      const hasAnyRunning = list.some(
        (j) => j.status === "queued" || j.status === "running" || j.status === "pausing",
      );
      return hasAnyRunning ? 2500 : false;
    },
  });

  const activeStudioJobQuery = useQuery({
    queryKey: ["studio-active-job"],
    queryFn: fetchActiveStudioJob,
    refetchInterval: (query) => (query.state.data?.active ? 2000 : 5000),
  });
  const anyStudioJobActive = Boolean(activeStudioJobQuery.data?.active);
  const activeStudioJobLabel = activeStudioJobQuery.data?.label ?? null;
  const maxConcurrentAutoJobs =
    activeStudioJobQuery.data?.max_concurrent_auto_jobs ?? (showPipelineType2 ? 20 : 1);
  const activeAutoJobsCount =
    activeStudioJobQuery.data?.active_auto_jobs_count ?? (anyStudioJobActive ? 1 : 0);
  const canStartNewAutoJob =
    activeStudioJobQuery.data?.can_start_new_auto_job ??
    (maxConcurrentAutoJobs > 1 ? activeAutoJobsCount < maxConcurrentAutoJobs : !anyStudioJobActive);
  const autoJobStartBlocked = !canStartNewAutoJob;

  const presets = presetsQuery.data ?? [];
  const jobs = jobsQuery.data ?? [];

  useEffect(() => {
    if (activeJobId === null && jobs.length > 0) {
      setActiveJobId(jobs[0].id);
    }
  }, [jobs, activeJobId]);

  const activeJobQuery = useQuery({
    queryKey: ["studio-auto-job", activeJobId],
    queryFn: () => fetchAutoPipelineJobDetail(activeJobId!),
    enabled: activeJobId !== null,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === "queued" || st === "running" || st === "pausing" ? 1200 : false;
    },
  });

  const activeJob: AutoPipelineJob | null =
    activeJobQuery.data ?? jobs.find((j) => j.id === activeJobId) ?? null;

  // Sync draft input values whenever new items load or get extracted URLs
  useEffect(() => {
    if (!activeJob) return;
    setStoryUrlDrafts((prev) => {
      const next = { ...prev };
      for (const it of activeJob.items) {
        if (next[it.id] === undefined) {
          next[it.id] = it.story_url || it.extracted_story_url || "";
        }
      }
      return next;
    });
    setChapterUrlDrafts((prev) => {
      const next = { ...prev };
      for (const it of activeJob.items) {
        if (next[it.id] === undefined) {
          next[it.id] = it.first_chapter_url || "";
        }
      }
      return next;
    });
    setAiPromptDrafts((prev) => {
      const next = { ...prev };
      for (const it of activeJob.items) {
        if (next[it.id] === undefined || (!next[it.id] && it.ai_prompt)) {
          next[it.id] = it.ai_prompt || "";
        }
      }
      return next;
    });
  }, [activeJob?.id, activeJob?.items]);

  // Refresh jobs list & Content warehouse whenever active job status/completed count changes
  useEffect(() => {
    if (!activeJob) return;
    if (
      activeJob.status === "completed" ||
      activeJob.status === "partial" ||
      activeJob.status === "waiting_input" ||
      activeJob.status === "paused" ||
      activeJob.status === "cancelled" ||
      activeJob.status === "failed"
    ) {
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
      void queryClient.invalidateQueries({ queryKey: ["story-site-issues"] });
      if (activeJob.completed_items > 0) {
        void queryClient.invalidateQueries({ queryKey: ["content-items"] });
        void queryClient.invalidateQueries({ queryKey: ["content-sources"] });
      }
    }
  }, [
    activeJob?.status,
    activeJob?.completed_items,
    activeJob?.waiting_items,
    activeJob?.failed_items,
    queryClient,
  ]);

  const parsedReelsUrls = useMemo(() => {
    const lines = reelsText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter((l) => /^https?:\/\//i.test(l));
    return Array.from(new Set(lines));
  }, [reelsText]);

  const suspiciousStoryUrls = useMemo(
    () => parsedReelsUrls.filter((u) => looksLikeStoryArticleUrl(u)),
    [parsedReelsUrls],
  );

  const startMutation = useMutation({
    mutationFn: () => {
      const parsedMax = maxChaptersInput.trim() ? Number(maxChaptersInput.trim()) : null;
      const validMax =
        parsedMax !== null && Number.isFinite(parsedMax) && parsedMax >= 1
          ? Math.min(250, Math.floor(parsedMax))
          : null;
      return startAutoPipelineJob({
        reels_urls: parsedReelsUrls,
        preset_ids: pipelineMode === "caption_only_wait_video" ? [] : selectedPresetIds,
        pipeline_mode: pipelineMode,
        pause_before_scrape: pauseBeforeScrape,
        append_link_to_caption: !noLinkInCaption,
        translate_to_en: translateToEn,
        max_chapters: validMax,
        max_concurrency: selectedConcurrency,
        project_id: selectedProjectId ? Number(selectedProjectId) : null,
        ai_video_enabled: pipelineMode === "caption_only_wait_video" ? aiVideoEnabled : false,
        ai_pause_before_generate:
          pipelineMode === "caption_only_wait_video" && aiVideoEnabled
            ? aiPauseBeforeGenerate
            : false,
        ai_video_config:
          pipelineMode === "caption_only_wait_video" && aiVideoEnabled ? aiVideoConfig : null,
      });
    },
    onSuccess: (created) => {
      setActiveJobId(created.id);
      setReelsText("");
      setBanner({
        tone: "ok",
        text:
          pipelineMode === "caption_only_wait_video"
            ? created.ai_video_enabled
              ? `Đã chạy Kiểu 2 + AI Muse 2 '${created.batch_slug}' cho ${created.total_items} Reels × ${created.ai_video_config?.videos_per_prompt ?? 1} video AI/prompt!`
              : `Đã chạy Kiểu 2 '${created.batch_slug}' cho ${created.total_items} nguồn (${created.max_concurrency} luồng)!`
            : showPipelineType2
              ? `Đã khởi chạy Kiểu 1 '${created.batch_slug}' cho ${created.total_items} Reels × ${selectedPresetIds.length} Preset (${created.max_concurrency} luồng)!`
              : `Đã khởi chạy Auto Render '${created.batch_slug}' cho ${created.total_items} Reels × ${selectedPresetIds.length} Preset (${created.max_concurrency} luồng)!`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["license-status"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const pauseJobMutation = useMutation({
    mutationFn: pauseAutoPipelineJob,
    onSuccess: (updated) => {
      queryClient.setQueryData(["studio-auto-job", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
      setBanner({
        tone: "ok",
        text:
          updated.status === "pausing"
            ? "Đã kích hoạt Dừng êm: các dòng đang xử lý sẽ chạy nốt rồi tự động tạm dừng và lưu trạng thái."
            : "Đã tạm dừng tiến trình và lưu trạng thái — bấm Tiếp tục bất kỳ lúc nào để chạy tiếp.",
      });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const resumeJobMutation = useMutation({
    mutationFn: ({ jobId, retryFailed }: { jobId: number; retryFailed?: boolean }) =>
      resumeAutoPipelineJob(jobId, {
        max_concurrency: selectedConcurrency,
        retry_failed: retryFailed ?? false,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["studio-auto-job", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
      setBanner({
        tone: "ok",
        text: `Đã tiếp tục tiến trình '${updated.batch_slug}' từ trạng thái đã lưu (${updated.max_concurrency} luồng).`,
      });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const cancelJobMutation = useMutation({
    mutationFn: cancelAutoPipelineJob,
    onSuccess: (updated) => {
      queryClient.setQueryData(["studio-auto-job", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-active-job"] });
      void queryClient.invalidateQueries({ queryKey: ["content-items"] });
      void queryClient.invalidateQueries({ queryKey: ["content-sources"] });
      setBanner({
        tone: "ok",
        text: `Đã hủy tiến trình '${updated.batch_slug}'. Các dòng đã hoàn thành trước đó vẫn được giữ nguyên trong Kho Content.`,
      });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const handleExportJobExcel = async (job: AutoPipelineJob) => {
    setExportingExcel(true);
    try {
      await downloadAutoPipelineExcel(job.id, `export_${job.batch_slug}.xlsx`);
      setBanner({ tone: "ok", text: `Đã tải file Excel 'export_${job.batch_slug}.xlsx'.` });
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Không thể xuất Excel.",
      });
    } finally {
      setExportingExcel(false);
    }
  };

  const handleExportJobBundle = async (job: AutoPipelineJob) => {
    let targetDir: string | null = null;
    if (window.desktopApi?.selectDirectory) {
      targetDir = await window.desktopApi.selectDirectory();
    } else {
      targetDir = window.prompt(
        "Nhập đường dẫn thư mục đích để xuất trọn gói Video + Excel:",
        job.output_dir,
      );
    }
    if (!targetDir || !targetDir.trim()) return;
    setExportingBundle(true);
    try {
      const res = await exportAutoPipelineBundle(job.id, {
        target_dir: targetDir.trim(),
        prefix_sequence: true,
        excel_filename: `export_${job.batch_slug}.xlsx`,
      });
      setBanner({ tone: "ok", text: res.message });
      if (window.desktopApi?.openLocalFolder) {
        void window.desktopApi.openLocalFolder(res.target_dir);
      }
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Không thể xuất trọn gói thư mục.",
      });
    } finally {
      setExportingBundle(false);
    }
  };

  const deleteJobMutation = useMutation({
    mutationFn: deleteAutoPipelineJob,
    onSuccess: (_data, deletedId) => {
      if (activeJobId === deletedId) setActiveJobId(null);
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["license-status"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const handleScanCommentForItem = async (item: AutoPipelineItem) => {
    setScanningCommentItemId(item.id);
    try {
      const res = await scanAutoPipelineItemComments(item.id);
      if (res.found && res.story_url) {
        setStoryUrlDrafts((prev) => ({ ...prev, [item.id]: res.story_url! }));
        setBanner({ tone: "ok", text: res.message });
      } else {
        setBanner({ tone: "error", text: res.message });
      }
      if (typeof res.fb_logged_in === "boolean") {
        setFbLoggedIn(res.fb_logged_in);
      }
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-job", activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Không thể quét bình luận Facebook.",
      });
    } finally {
      setScanningCommentItemId(null);
    }
  };

  const handleResumeWithStoryUrl = async (item: AutoPipelineItem) => {
    const url = (storyUrlDrafts[item.id] ?? item.story_url ?? "").trim();
    if (!url) {
      setBanner({ tone: "error", text: "Vui lòng nhập Link Truyện hợp lệ trước khi bấm Cào tiếp." });
      return;
    }
    setResumingItemId(item.id);
    try {
      await resumeAutoPipelineItem(item.id, {
        story_url: url,
        translate_to_en: translateToEn,
      });
      const isType2ActiveJob = (activeJob?.preset_ids.length ?? 0) === 0;
      setBanner({
        tone: "ok",
        text: isType2ActiveJob
          ? `Đã gửi Link Truyện cho Reels #${item.index_number} — đang cào & tạo Gói Nguồn Kiểu 2...`
          : `Đã gửi Link Truyện cho Reels #${item.index_number} — đang cào & render tiếp...`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-job", activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
    } catch (err) {
      setBanner({ tone: "error", text: err instanceof Error ? err.message : "Lỗi chạy tiếp." });
    } finally {
      setResumingItemId(null);
    }
  };

  const handleResumeWithChapterUrl = async (item: AutoPipelineItem) => {
    const chUrl = (chapterUrlDrafts[item.id] ?? item.first_chapter_url ?? "").trim();
    if (!chUrl) {
      setBanner({
        tone: "error",
        text: "Vui lòng nhập Link Chương 1 thủ công hoặc sửa Link Truyện để cào lại.",
      });
      return;
    }
    setResumingItemId(item.id);
    try {
      await resumeAutoPipelineItem(item.id, {
        first_chapter_url: chUrl,
        skip_scrape: true,
      });
      const isType2ActiveJob = (activeJob?.preset_ids.length ?? 0) === 0;
      setBanner({
        tone: "ok",
        text: isType2ActiveJob
          ? `Đã áp dụng Link Chương 1 thủ công cho Reels #${item.index_number} — đang lưu Gói Nguồn vào Tab Content...`
          : `Đã áp dụng Link Chương 1 thủ công cho Reels #${item.index_number} — đang render Preset...`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-job", activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
    } catch (err) {
      setBanner({ tone: "error", text: err instanceof Error ? err.message : "Lỗi chạy tiếp." });
    } finally {
      setResumingItemId(null);
    }
  };

  const handleRetryRipPrompt = async (item: AutoPipelineItem) => {
    setResumingItemId(item.id);
    try {
      await resumeAutoPipelineItem(item.id, { retry_rip_prompt: true });
      setBanner({
        tone: "ok",
        text: `Đang gửi lại Reels #${item.index_number} lên TTD Ripper (1 part)...`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-job", activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
    } catch (err) {
      setBanner({ tone: "error", text: err instanceof Error ? err.message : "Không rip lại được prompt." });
    } finally {
      setResumingItemId(null);
    }
  };

  const handleGenerateAiWithPrompt = async (item: AutoPipelineItem) => {
    const promptVal = (aiPromptDrafts[item.id] ?? item.ai_prompt ?? "").trim();
    if (!promptVal) {
      setBanner({ tone: "error", text: "Vui lòng nhập hoặc Rip Prompt trước khi tạo video Muse 2." });
      return;
    }
    setResumingItemId(item.id);
    try {
      await resumeAutoPipelineItem(item.id, {
        ai_prompt: promptVal,
        retry_failed_variants_only: true,
      });
      setBanner({
        tone: "ok",
        text: `Đã gửi Prompt cho Reels #${item.index_number} — đang tạo video bằng Dopie Muse 2...`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-job", activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
    } catch (err) {
      setBanner({ tone: "error", text: err instanceof Error ? err.message : "Không gọi được Dopie Muse 2." });
    } finally {
      setResumingItemId(null);
    }
  };

  const handleRetryFailedAiVariants = async (item: AutoPipelineItem) => {
    setResumingItemId(item.id);
    try {
      await resumeAutoPipelineItem(item.id, { retry_failed_variants_only: true });
      setBanner({
        tone: "ok",
        text: `Đang chạy bù các video Muse 2 bị lỗi của Reels #${item.index_number} (giữ nguyên video đã xong)...`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-job", activeJobId] });
      void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] });
    } catch (err) {
      setBanner({ tone: "error", text: err instanceof Error ? err.message : "Không chạy lại được video lỗi." });
    } finally {
      setResumingItemId(null);
    }
  };

  const togglePreset = (id: number) => {
    setSelectedPresetIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const openPresetPreview = (preset: StudioPresetItem) => {
    if (!preset.preview_stream_url || !preset.preview_thumbnail_url || !preset.preview_video_path) {
      return;
    }
    setPreviewState({
      videos: [
        {
          name: `Preview · ${preset.name}`,
          stem: preset.name,
          extension: "mp4",
          path: preset.preview_video_path,
          size_bytes: preset.preview_size_bytes,
          duration_seconds: preset.preview_duration_seconds,
          width: null,
          height: null,
          aspect_ratio: "9:16",
          fps: null,
          codec: null,
          modified_at: preset.updated_at,
          thumbnail_url: preset.preview_thumbnail_url,
          stream_url: preset.preview_stream_url,
        },
      ],
      index: 0,
    });
  };

  const openSingleVideo = (
    path: string,
    name: string,
    thumbUrl: string,
    streamUrl: string,
    updatedAt: string,
  ) => {
    setPreviewState({
      videos: [
        {
          name,
          stem: name,
          extension: "mp4",
          path,
          size_bytes: 0,
          duration_seconds: null,
          width: null,
          height: null,
          aspect_ratio: "9:16",
          fps: null,
          codec: null,
          modified_at: updatedAt,
          thumbnail_url: thumbUrl,
          stream_url: streamUrl,
        },
      ],
      index: 0,
    });
  };

  const handleCopy = async (text: string, key: string) => {
    if (!text) return;
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 1500);
  };

  const isType2 = showPipelineType2 && pipelineMode === "caption_only_wait_video";
  const activeJobIsType2 = activeJob !== null && activeJob.preset_ids.length === 0;
  const hasHeavyAiSelected = useMemo(() => {
    if (isType2) return false;
    const selectedSet = new Set(selectedPresetIds);
    return presets.some(
      (p) =>
        selectedSet.has(p.id) &&
        (p.enhance_mode === "ai_realesrgan" || p.subtitle_enabled),
    );
  }, [isType2, presets, selectedPresetIds]);
  const totalExpectedOutputs = isType2
    ? aiVideoEnabled
      ? parsedReelsUrls.length * aiVideoConfig.videos_per_prompt
      : parsedReelsUrls.length
    : parsedReelsUrls.length * selectedPresetIds.length;
  const aiVideoMissingKey = isType2 && aiVideoEnabled && !aiDopieConfigured;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border border-amber-500/30 bg-gradient-to-r from-amber-950/35 via-zinc-900/70 to-zinc-900/70 p-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded-md bg-amber-500/20 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
              {showPipelineType2 ? "Auto Pipeline · Kiểu 1 & Kiểu 2" : "Auto Pipeline"}
            </span>
            <h2 className="text-lg font-semibold text-white">
              Tự động hóa từ Link Reels → Video mẫu đối chiếu → Cào Truyện → Tab Content
            </h2>
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            {showPipelineType2 ? (
              <>
                Chọn <strong>Kiểu 1</strong> để render ngay qua 1..N Preset, hoặc <strong>Kiểu 2</strong> để chỉ tải Video mẫu đối chiếu + cào truyện + tạo Caption rồi lưu Gói Nguồn chờ bạn gắn nhiều video vào sau.
              </>
            ) : (
              "Tự động tải Video mẫu đối chiếu, đăng truyện và render ngay qua 1..N Preset để đẩy sang Tab Content."
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-[11px] font-medium ${
              isStoryCmsConfigured(storyConfigQuery.data)
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                : "border-amber-500/40 bg-amber-500/10 text-amber-200"
            }`}
          >
            CMS đích: {formatCmsTargetBadge(storyConfigQuery.data)}
          </span>
          <button
            type="button"
            onClick={() =>
              void openInApp(
                "https://www.facebook.com",
                "Đăng nhập Facebook (dùng để tự bắt link ở Comment & tải Reels)",
              )
            }
            title="Đăng nhập Facebook 1 lần trong trình duyệt tích hợp để tự động quét link truyện ở comment và tải các Reels yêu cầu đăng nhập"
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
              fbLoggedIn
                ? "border-sky-500/45 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                : "border-zinc-700 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
            }`}
          >
            <LogIn className="h-3.5 w-3.5 text-sky-400" />
            {fbLoggedIn ? "Facebook: Đã đăng nhập" : "Đăng nhập Facebook"}
          </button>
          {onOpenSiteIssues && (
            <button
              type="button"
              onClick={onOpenSiteIssues}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
                unfixedSiteIssuesCount > 0
                  ? "border-rose-500/50 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25"
                  : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:bg-zinc-800"
              }`}
            >
              <Flag className="h-3.5 w-3.5 text-rose-400" />
              Tab Báo lỗi
              {unfixedSiteIssuesCount > 0 && (
                <span className="rounded-full bg-rose-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
                  {unfixedSiteIssuesCount}
                </span>
              )}
            </button>
          )}
          {onOpenContentTab && (
            <button
              type="button"
              onClick={onOpenContentTab}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3.5 py-2 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25"
            >
              <Clapperboard className="h-4 w-4" />
              Mở Tab Content
            </button>
          )}
        </div>
      </div>

      {/* License Quota Strip */}
      {licEnt && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-900/60 px-3.5 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-2.5">
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                TIER_BADGE_META[licTier]?.badgeCls || "bg-zinc-800 text-zinc-200"
              }`}
            >
              Gói {TIER_BADGE_META[licTier]?.label || licTier}
            </span>
            <span className="text-zinc-300">
              Hôm nay:{" "}
              <strong className="text-white">
                {licUsage?.auto_reels_links ?? 0}/{formatLimitLabel(licEnt.auto_reels_daily_limit, "link")}
              </strong>
            </span>
            <span className="text-zinc-500">·</span>
            <span className="text-zinc-400">
              Tối đa/job:{" "}
              <strong className="text-zinc-200">
                {formatLimitLabel(licEnt.auto_reels_max_urls_per_job, "link")}
              </strong>
            </span>
            <span className="text-zinc-500">·</span>
            <span className="text-zinc-400">
              Preset/Reels:{" "}
              <strong className="text-zinc-200">
                {formatLimitLabel(licEnt.auto_reels_max_presets_per_job, "preset")}
              </strong>
            </span>
            <span className="text-zinc-500">·</span>
            <span className="text-zinc-400">
              Tối đa: <strong className="text-amber-300">{licEnt.max_concurrency} luồng</strong>
            </span>
            {!licEnt.allow_ai_subtitles && (
              <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                Không hỗ trợ Whisper
              </span>
            )}
          </div>
          {onOpenLicenseTab && (
            <button
              type="button"
              onClick={onOpenLicenseTab}
              className="rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
            >
              Xem hạn mức / Nâng cấp
            </button>
          )}
        </div>
      )}

      {/* Mode Switcher: Kiểu 1 vs Kiểu 2 */}
      <div className={showPipelineType2 ? "grid gap-3 md:grid-cols-2" : "grid grid-cols-1 gap-3"}>
        <button
          type="button"
          onClick={() => setPipelineMode("render_with_presets")}
          className={`flex items-start gap-3 rounded-2xl border p-3.5 text-left transition ${
            !isType2
              ? "border-amber-500/70 bg-amber-500/10"
              : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
          }`}
        >
          <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-500/20 text-xs font-bold text-amber-300">
            {showPipelineType2 ? "1" : <Wand2 className="h-4 w-4" />}
          </div>
          <div>
            <div className="text-xs font-semibold text-white">
              {showPipelineType2
                ? "Kiểu 1 · Chọn 1 hoặc nhiều Preset (Trả ra Video luôn)"
                : "Auto Render Video theo Preset (Trả ra Video luôn)"}
            </div>
            <div className="mt-0.5 text-[11px] text-zinc-400">
              Tải video gốc làm Video mẫu đối chiếu + cào truyện + render FFmpeg ra M video sẵn sàng đăng ngay.
            </div>
          </div>
        </button>

        {showPipelineType2 && (
          <button
            type="button"
            onClick={() => setPipelineMode("caption_only_wait_video")}
            className={`flex items-start gap-3 rounded-2xl border p-3.5 text-left transition ${
              isType2
                ? "border-emerald-500/70 bg-emerald-500/10"
                : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700"
            }`}
          >
            <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-500/20 text-xs font-bold text-emerald-300">
              2
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-white">
                <span>Kiểu 2 · Chỉ Cào truyện &amp; Tạo Caption (Chờ gắn nhiều Video sau)</span>
                <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                  Bản Full
                </span>
              </div>
              <div className="mt-0.5 text-[11px] text-zinc-400">
                Không cần chọn Preset. Tải kèm Video mẫu đối chiếu + cào truyện + ghép Caption &amp; Link Ch1 → lưu vào <strong>Tab Content → Gói Nguồn</strong> để bạn gắn 1 hoặc nhiều video tự dựng.
              </div>
            </div>
          </button>
        )}
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/35 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* Input Row: Left Reels URLs, Right Presets */}
      <div className="grid gap-4 xl:grid-cols-[1.15fr_1fr]">
        {/* Left: Reels URLs Input */}
        <div className="flex flex-col space-y-3 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-amber-600 text-[11px] font-bold text-white">
                1
              </span>
              <h3 className="text-sm font-semibold text-white">
                Nhập 1 hoặc nhiều link Facebook Reels ({parsedReelsUrls.length} link)
              </h3>
            </div>
            {reelsText.trim() && (
              <button
                type="button"
                onClick={() => setReelsText("")}
                className="text-[11px] text-zinc-400 hover:text-white"
              >
                Xóa trắng
              </button>
            )}
          </div>

          <textarea
            rows={7}
            value={reelsText}
            onChange={(e) => setReelsText(e.target.value)}
            placeholder={
              "Dán mỗi dòng 1 link Facebook Reels:\nhttps://www.facebook.com/reel/1234567890\nhttps://www.facebook.com/reel/9876543210"
            }
            className="w-full flex-1 rounded-xl border border-zinc-800 bg-zinc-950 p-3 font-mono text-xs leading-relaxed text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
          />

          {suspiciousStoryUrls.length > 0 && (
            <div className="rounded-xl border border-amber-500/45 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
              <strong>Lưu ý kiểm tra lại link đầu vào:</strong> Phát hiện {suspiciousStoryUrls.length} đường dẫn giống <strong>link bài viết/truyện</strong> (không phải link video Reels):{" "}
              <code className="break-all text-amber-100">{suspiciousStoryUrls[0]}</code>. Nếu chỉ muốn cào truyện hãy dùng tab <strong>Cào &amp; Đăng Truyện</strong>; còn ở Auto Pipeline hãy dán link Facebook Reels (<code>facebook.com/reel/...</code>).
            </div>
          )}

          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={pauseBeforeScrape}
              onChange={(e) => setPauseBeforeScrape(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-amber-500"
            />
            <span>
              <strong>Tạm dừng duyệt link truyện trước khi cào</strong>{" "}
              <span className="text-zinc-500">
                (nếu bỏ tick: tự chạy liền mạch các dòng có link, chỉ dừng dòng thiếu link hoặc cào lỗi)
              </span>
            </span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={translateToEn}
              onChange={(e) => {
                setTranslateTouched(true);
                setTranslateToEn(e.target.checked);
              }}
              className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 text-indigo-500"
            />
            <span>
              <strong>Tự dịch truyện sang Tiếng Anh</strong>{" "}
              <span className="text-zinc-500">
                ({translateToEn
                  ? "Đang bật · chỉ dịch khi truyện khác tiếng Anh"
                  : "Đang tắt · giữ nguyên ngôn ngữ gốc của truyện"})
              </span>
            </span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-sky-500/30 bg-sky-950/20 px-3 py-2 text-xs text-zinc-200">
            <input
              type="checkbox"
              checked={noLinkInCaption}
              onChange={(e) => {
                const next = e.target.checked;
                setNoLinkInCaption(next);
                try {
                  window.localStorage.setItem("studio_auto_no_link_in_caption", next ? "1" : "0");
                } catch {
                  // ignore
                }
              }}
              className="h-3.5 w-3.5 rounded border-zinc-600 bg-zinc-900 accent-sky-500"
            />
            <Link2Off className="h-3.5 w-3.5 shrink-0 text-sky-400" />
            <span>
              <strong>Không ghép Link Chương 1 vào Caption</strong>{" "}
              <span className="text-zinc-400">
                ({noLinkInCaption
                  ? "Đang bật · Caption sạch không chứa URL; Link Chương 1 vẫn lưu riêng cho Bình luận đầu tiên"
                  : "Đang tắt · Tự ghép Link Chương 1 vào cuối Caption"})
              </span>
            </span>
          </label>

          <div className="grid gap-2 sm:grid-cols-2">
            <label className="flex items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-300">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <BookOpen className="h-3.5 w-3.5 text-violet-400" />
                Giới hạn chap cào
              </span>
              <input
                type="number"
                min={1}
                max={250}
                value={maxChaptersInput}
                onChange={(e) => {
                  setMaxChaptersTouched(true);
                  setMaxChaptersInput(e.target.value);
                }}
                placeholder="Cào hết"
                className="w-24 rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-right text-xs text-white placeholder:text-zinc-500 focus:border-amber-500 focus:outline-none"
              />
            </label>

            <label className="flex items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-300">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <FolderKanban className="h-3.5 w-3.5 text-indigo-400" />
                Dự án đích
              </span>
              <select
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="max-w-[170px] rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-white focus:border-amber-500 focus:outline-none"
              >
                <option value="">Chưa gán dự án</option>
                {projects
                  .filter((p) => p.status === "active")
                  .map((p) => (
                    <option key={p.id} value={String(p.id)}>
                      {p.name} ({p.total_count})
                    </option>
                  ))}
              </select>
            </label>
          </div>
        </div>

        {/* Right: Multi-select Presets */}
        <div className="flex flex-col space-y-3 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-fuchsia-600 text-[11px] font-bold text-white">
                2
              </span>
              <h3 className="text-sm font-semibold text-white">
                {isType2
                  ? "Cấu hình đầu ra Kiểu 2 (Tự động AI Video Muse 2)"
                  : `Chọn Preset áp dụng (${selectedPresetIds.length} đã chọn)`}
              </h3>
            </div>
            {!isType2 && (
              <div className="flex items-center gap-1.5">
                {presets.length > 0 && (
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedPresetIds(
                        selectedPresetIds.length === presets.length ? [] : presets.map((p) => p.id),
                      )
                    }
                    className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                  >
                    {selectedPresetIds.length === presets.length ? "Bỏ chọn hết" : "Chọn tất cả"}
                  </button>
                )}
                {onOpenPresetEditor && (
                  <button
                    type="button"
                    onClick={onOpenPresetEditor}
                    className="rounded-md border border-fuchsia-500/40 bg-fuchsia-500/10 px-2 py-1 text-[11px] text-fuchsia-300 hover:bg-fuchsia-500/20"
                  >
                    + Sửa / Tạo Preset
                  </button>
                )}
              </div>
            )}
          </div>

          <div className={isType2 ? "flex-1 pr-0.5" : "max-h-[250px] flex-1 space-y-2 overflow-y-auto pr-1"}>
            {isType2 ? (
              <AiVideoType2Panel
                enabled={aiVideoEnabled}
                onToggleEnabled={(next) => {
                  setAiVideoEnabled(next);
                  try {
                    window.localStorage.setItem(
                      "studio_auto_type2_ai_video_enabled",
                      next ? "1" : "0",
                    );
                  } catch {
                    // ignore
                  }
                }}
                pauseBeforeGenerate={aiPauseBeforeGenerate}
                onChangePauseBeforeGenerate={setAiPauseBeforeGenerate}
                config={aiVideoConfig}
                onChangeConfig={setAiVideoConfig}
                reelsCount={parsedReelsUrls.length}
                onDopieConfiguredChange={setAiDopieConfigured}
              />
            ) : presets.length === 0 ? (
              <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-800 py-10 text-center text-xs text-zinc-400">
                <Sparkles className="mb-2 h-6 w-6 text-zinc-600" />
                Chưa có Preset nào. Tạo Preset ở mục Canvas &amp; Preset Editor trước nhé!
              </div>
            ) : (
              presets.map((preset) => {
                const checked = selectedPresetIds.includes(preset.id);
                return (
                  <div
                    key={preset.id}
                    onClick={() => togglePreset(preset.id)}
                    className={`flex cursor-pointer items-center justify-between gap-2 rounded-xl border p-2.5 transition ${
                      checked
                        ? "border-amber-500/80 bg-amber-500/10"
                        : "border-zinc-800 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePreset(preset.id)}
                        onClick={(e) => e.stopPropagation()}
                        className="h-4 w-4 rounded border-zinc-600 bg-zinc-900 text-amber-500"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-xs font-semibold text-white">
                          {preset.name}
                        </div>
                        <div className="mt-0.5 flex flex-wrap gap-1 text-[10px] text-zinc-400">
                          {preset.filter_name && <span>{preset.filter_name}</span>}
                          <span>· Zoom {preset.zoom_percent}%</span>
                          <span>· {preset.speed}x</span>
                          {preset.subtitle_enabled && <span className="text-sky-300">· Sub EN</span>}
                          {preset.outro_name && <span className="text-violet-300">· Outro</span>}
                        </div>
                      </div>
                    </div>
                    {preset.preview_stream_url && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openPresetPreview(preset);
                        }}
                        className="inline-flex shrink-0 items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[10px] text-indigo-200 hover:bg-indigo-500/25"
                      >
                        <Play className="h-2.5 w-2.5 fill-current" />
                        Preview
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* Launch Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-amber-500/35 bg-gradient-to-r from-amber-950/40 via-zinc-900 to-indigo-950/40 p-4">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Wand2 className="h-4 w-4 text-amber-400" />
            <span>
              {isType2 ? (
                aiVideoEnabled ? (
                  <>
                    Kiểu 2 + AI Muse 2 · {parsedReelsUrls.length} Reels ×{" "}
                    {aiVideoConfig.videos_per_prompt} video/prompt ={" "}
                    <span className="text-violet-300">
                      {totalExpectedOutputs} video AI tự gắn vào Kho Content
                    </span>
                  </>
                ) : (
                  <>
                    Kiểu 2 · {parsedReelsUrls.length} nguồn →{" "}
                    <span className="text-emerald-300">
                      {parsedReelsUrls.length} Gói Nguồn (kèm Video mẫu đối chiếu) chờ gắn video
                    </span>
                  </>
                )
              ) : (
                <>
                  {parsedReelsUrls.length} Reels × {selectedPresetIds.length} Preset ={" "}
                  <span className="text-amber-300">tối đa {totalExpectedOutputs} Content mới</span>
                </>
              )}
            </span>
          </div>
          <p className="text-xs text-zinc-400">
            {isType2
              ? aiVideoEnabled
                ? `Tự động gửi từng Reels lên TTD Ripper (1 part) → tạo ${aiVideoConfig.videos_per_prompt} video Dopie muse-2 (${aiVideoConfig.resolution}, ${aiVideoConfig.aspect_ratio}, ${aiVideoConfig.duration}s) → tải về & tự gắn vào Gói Nguồn.`
                : noLinkInCaption
                  ? "Mỗi Reels lưu thành 1 Gói Nguồn độc lập (kèm Video mẫu đối chiếu + Caption sạch không ghép link; Link Chap 1 lưu riêng cho bình luận) vào Tab Content."
                  : "Mỗi Reels lưu thành 1 Gói Nguồn độc lập (kèm Video mẫu đối chiếu + Caption Reels ghép Link Chap 1) vào Tab Content → chờ bạn gắn nhiều video sau."
              : noLinkInCaption
                ? "Mỗi video đầu ra lưu thành 1 dòng Content độc lập gồm: Video đã biên tập + Caption sạch không ghép link (Link Chap 1 lưu riêng cho bình luận đầu tiên)."
                : "Mỗi video đầu ra lưu thành 1 dòng Content độc lập gồm: Video đã biên tập + Caption Reels (bỏ link cũ) ghép Link Chap 1."}
            {hasHeavyAiSelected && (
              <span className="ml-1.5 text-amber-300">
                (Model AI Upscale / phụ đề tự xếp hàng 1 luồng để chạy mượt; các bước khác vẫn chạy {configuredConcurrency} luồng)
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200">
            <Settings className="h-3.5 w-3.5 text-amber-400" />
            <span>Luồng song song:</span>
            <select
              value={selectedConcurrency}
              onChange={(e) => {
                setConcurrencyTouched(true);
                setSelectedConcurrency(Number(e.target.value));
              }}
              className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-xs font-semibold text-white focus:border-amber-500 focus:outline-none"
            >
              {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => {
                const lockedConc = n > maxAllowedConcurrency;
                return (
                  <option key={n} value={n} disabled={lockedConc}>
                    {n} luồng
                    {lockedConc
                      ? ` (Khóa · Cần gói ${n <= 5 ? "Pro" : "Studio"})`
                      : n === configuredConcurrency
                        ? " (Cài đặt)"
                        : ""}
                  </option>
                );
              })}
            </select>
            {onOpenSettingsTab && (
              <button
                type="button"
                onClick={onOpenSettingsTab}
                className="rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-200 hover:bg-amber-500/25"
              >
                Cài đặt
              </button>
            )}
          </div>

          <button
            type="button"
            disabled={
              totalExpectedOutputs === 0 ||
              startMutation.isPending ||
              autoJobStartBlocked ||
              suspiciousStoryUrls.length > 0 ||
              aiVideoMissingKey
            }
            onClick={() => startMutation.mutate()}
            title={
              aiVideoMissingKey
                ? "Hãy nhập Dopie API Key ở khung Cấu hình AI Video trước khi chạy"
                : autoJobStartBlocked
                  ? maxConcurrentAutoJobs > 1
                    ? `Đang chạy ${activeAutoJobsCount}/${maxConcurrentAutoJobs} phiên Auto cùng lúc (đạt giới hạn Bản Full)`
                    : activeStudioJobLabel
                      ? `Đang có ${activeStudioJobLabel} chạy — Bản Lite chỉ cho phép 1 job chạy cùng lúc`
                      : "Bản Lite chỉ cho phép 1 job chạy cùng lúc"
                  : undefined
            }
            className="inline-flex items-center gap-2 rounded-xl bg-amber-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-amber-950/40 transition hover:bg-amber-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {startMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Wand2 className="h-4 w-4" />
            )}
            {aiVideoMissingKey
              ? "Cần nhập Dopie API Key"
              : autoJobStartBlocked
                ? maxConcurrentAutoJobs > 1
                  ? `Đạt giới hạn ${activeAutoJobsCount}/${maxConcurrentAutoJobs} job`
                  : "Đang có 1 job chạy (Chờ hoàn tất)"
                : maxConcurrentAutoJobs > 1 && activeAutoJobsCount > 0
                  ? `Chạy thêm phiên Auto (${activeAutoJobsCount}/${maxConcurrentAutoJobs})`
                  : "Bắt đầu Tự động hóa"}
          </button>
        </div>
        {autoJobStartBlocked && (
          <div className="w-full rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
            {maxConcurrentAutoJobs > 1 ? (
              <>
                Đang chạy đồng thời <strong>{activeAutoJobsCount}/{maxConcurrentAutoJobs}</strong> phiên Auto Pipeline (mức tối đa của Bản Full). Vui lòng chờ 1 phiên hoàn tất, bấm Tạm dừng hoặc Hủy trước khi chạy thêm.
              </>
            ) : (
              <>
                Đang có <strong>{activeStudioJobLabel || "1 tiến trình"}</strong> hoạt động. Bản Lite chỉ cho phép chạy <strong>1 job cùng lúc</strong> để đảm bảo ổn định RAM và tránh lỗi quá tải CMS — vui lòng chờ hoàn tất, bấm Tạm dừng hoặc Hủy job đang chạy trước.
              </>
            )}
          </div>
        )}
        {!autoJobStartBlocked && maxConcurrentAutoJobs > 1 && activeAutoJobsCount > 0 && (
          <div className="w-full rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-200">
            <strong>Bản Full · Chạy nhiều phiên cùng lúc:</strong> Đang chạy song song{" "}
            <strong>
              {activeAutoJobsCount}/{maxConcurrentAutoJobs}
            </strong>{" "}
            phiên Auto Pipeline — bạn có thể dán thêm link và bấm chạy phiên mới ngay mà không cần đợi phiên cũ xong.
          </div>
        )}
      </div>

      {/* Live Progress & History */}
      <div className="grid gap-4 xl:grid-cols-[260px_1fr]">
        {/* Left: Auto Job History */}
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-3.5">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Lịch sử Auto ({jobs.length})
              </span>
              {activeAutoJobsCount > 0 && (
                <span className="rounded-full bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                  {activeAutoJobsCount} chạy
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => void queryClient.invalidateQueries({ queryKey: ["studio-auto-jobs"] })}
              className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${jobsQuery.isFetching ? "animate-spin" : ""}`} />
            </button>
          </div>

          <div className="max-h-[460px] space-y-1.5 overflow-y-auto pr-1">
            {jobs.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">
                Chưa có phiên Auto nào.
              </div>
            ) : (
              jobs.map((job) => {
                const selected = activeJob?.id === job.id;
                const isRunning =
                  job.status === "running" || job.status === "queued" || job.status === "pausing";
                return (
                  <div
                    key={job.id}
                    onClick={() => setActiveJobId(job.id)}
                    className={`group flex cursor-pointer items-center justify-between gap-2 rounded-xl border p-2.5 text-xs transition ${
                      selected
                        ? "border-amber-500/70 bg-amber-500/15"
                        : "border-zinc-800 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        {isRunning ? (
                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-amber-400" />
                        ) : job.status === "paused" || job.status === "waiting_input" ? (
                          <PauseCircle className="h-3.5 w-3.5 shrink-0 text-amber-300" />
                        ) : job.status === "completed" ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        ) : (
                          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />
                        )}
                        <span className="truncate font-medium text-zinc-100">{job.batch_slug}</span>
                        {job.preset_ids.length === 0 && (
                          <span className="shrink-0 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9px] font-semibold text-emerald-300">
                            Kiểu 2
                          </span>
                        )}
                        {job.ai_video_enabled && (
                          <span className="shrink-0 rounded bg-violet-500/25 px-1.5 py-0.5 text-[9px] font-semibold text-violet-200">
                            Muse 2 ×{job.ai_video_config?.videos_per_prompt ?? 1}
                          </span>
                        )}
                        {job.append_link_to_caption === false && (
                          <span className="shrink-0 rounded bg-sky-500/20 px-1.5 py-0.5 text-[9px] font-semibold text-sky-300">
                            Không link
                          </span>
                        )}
                      </div>
                      <div className="mt-1 flex items-center justify-between text-[10px] text-zinc-400">
                        <span>
                          {job.completed_items}/{job.total_items} xong
                          {(job.paused_items ?? 0) > 0 ? ` · ${job.paused_items} dừng` : ""}
                          {job.waiting_items > 0 ? ` · ${job.waiting_items} chờ` : ""}
                          {job.failed_items > 0 ? ` · ${job.failed_items} lỗi` : ""}
                        </span>
                        <span>{Math.round(job.overall_progress_percent)}%</span>
                      </div>
                    </div>

                    {!isRunning && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteJobMutation.mutate(job.id);
                        }}
                        title="Xóa lịch sử"
                        className="rounded p-1 text-zinc-500 opacity-0 hover:bg-rose-500/20 hover:text-rose-300 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Active Auto Job Items */}
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          {!activeJob ? (
            <div className="flex h-full min-h-[220px] flex-col items-center justify-center text-center text-xs text-zinc-500">
              <Clock className="mb-2 h-7 w-7 text-zinc-700" />
              Dán link Reels &amp; chọn Preset rồi bấm <strong>Bắt đầu Tự động hóa</strong> để theo dõi từng bước tại đây.
            </div>
          ) : (
            <div className="space-y-4">
              {/* Top Job Header */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 pb-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-white">{activeJob.batch_slug}</h3>
                    <AutoJobBadge status={activeJob.status} />
                    {activeJob.append_link_to_caption === false && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 text-[10px] font-medium text-sky-300">
                        <Link2Off className="h-2.5 w-2.5" /> Không ghép link caption
                      </span>
                    )}
                    {activeJobIsType2 ? (
                      <>
                        <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                          {activeJob.ai_video_enabled
                            ? "Kiểu 2 · Tự động AI Video"
                            : "Kiểu 2 · Chờ gắn Video"}
                        </span>
                        {activeJob.ai_video_enabled && activeJob.ai_video_config && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-violet-500/40 bg-violet-500/15 px-2 py-0.5 text-[10px] font-medium text-violet-200">
                            <Bot className="h-2.5 w-2.5" />
                            Muse 2 ·{" "}
                            {activeJob.ai_video_config.server_id === "auto"
                              ? "Rẻ nhất (Auto)"
                              : activeJob.ai_video_config.server_id.toUpperCase()}{" "}
                            · {activeJob.ai_video_config.videos_per_prompt} video/prompt ·{" "}
                            {activeJob.ai_video_config.resolution} · {activeJob.ai_video_config.aspect_ratio} ·{" "}
                            {activeJob.ai_video_config.duration}s
                          </span>
                        )}
                      </>
                    ) : (
                      activeJob.preset_names.map((pn) => (
                        <span
                          key={pn}
                          className="rounded-full border border-fuchsia-500/35 bg-fuchsia-500/10 px-2 py-0.5 text-[10px] text-fuchsia-300"
                        >
                          {pn}
                        </span>
                      ))
                    )}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-zinc-400">
                    <span>
                      Xong: <strong className="text-emerald-300">{activeJob.completed_items}</strong> /{" "}
                      {activeJob.total_items}
                    </span>
                    <span>· {activeJob.max_concurrency ?? 2} luồng song song</span>
                    {activeJob.max_chapters && (
                      <span>· Tối đa {activeJob.max_chapters} chap</span>
                    )}
                    {activeJob.project_name && (
                      <span className="text-indigo-300">· Dự án: {activeJob.project_name}</span>
                    )}
                    {(activeJob.paused_items ?? 0) > 0 && (
                      <span>
                        · Tạm dừng:{" "}
                        <strong className="text-amber-300">{activeJob.paused_items}</strong>
                      </span>
                    )}
                    {activeJob.waiting_items > 0 && (
                      <span>
                        · Chờ nhập tay:{" "}
                        <strong className="text-amber-300">{activeJob.waiting_items}</strong>
                      </span>
                    )}
                    {activeJob.failed_items > 0 && (
                      <span>
                        · Lỗi:{" "}
                        <strong className="text-rose-300">{activeJob.failed_items}</strong>
                      </span>
                    )}
                    {activeJob.excel_export_path && (
                      <span className="text-emerald-300/90">· Đã tự xuất .xlsx trong thư mục</span>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {/* Graceful Pause */}
                  {(activeJob.status === "queued" ||
                    activeJob.status === "running" ||
                    activeJob.status === "waiting_input") && (
                    <button
                      type="button"
                      disabled={pauseJobMutation.isPending}
                      onClick={() => pauseJobMutation.mutate(activeJob.id)}
                      title="Dừng êm: hoàn thành nốt các dòng đang chạy dở rồi tạm dừng & lưu state"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
                    >
                      <Pause className="h-3.5 w-3.5" />
                      Tạm dừng
                    </button>
                  )}

                  {activeJob.status === "pausing" && (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Đang chờ xong dòng dở...
                    </span>
                  )}

                  {/* Resume Paused / Retry Failed/Cancelled */}
                  {activeJob.status === "paused" && (
                    <button
                      type="button"
                      disabled={resumeJobMutation.isPending || autoJobStartBlocked}
                      onClick={() =>
                        resumeJobMutation.mutate({ jobId: activeJob.id, retryFailed: false })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      <Play className="h-3.5 w-3.5 fill-current" />
                      Tiếp tục ({activeJob.paused_items || "từ state"})
                    </button>
                  )}

                  {(activeJob.status === "partial" ||
                    activeJob.status === "failed" ||
                    activeJob.status === "cancelled") &&
                    activeJob.completed_items < activeJob.total_items && (
                      <button
                        type="button"
                        disabled={resumeJobMutation.isPending || autoJobStartBlocked}
                        onClick={() =>
                          resumeJobMutation.mutate({ jobId: activeJob.id, retryFailed: true })
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/50 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Chạy lại dòng chưa xong
                      </button>
                    )}

                  {/* Immediate Cancel */}
                  {(activeJob.status === "queued" ||
                    activeJob.status === "running" ||
                    activeJob.status === "pausing" ||
                    activeJob.status === "paused" ||
                    activeJob.status === "waiting_input") && (
                    <button
                      type="button"
                      disabled={cancelJobMutation.isPending}
                      onClick={() => {
                        if (
                          window.confirm(
                            "Hủy ngay tiến trình Auto này? Các dòng đã hoàn thành vẫn được giữ nguyên trong Kho Content.",
                          )
                        ) {
                          cancelJobMutation.mutate(activeJob.id);
                        }
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/50 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
                    >
                      <Square className="h-3 w-3 fill-current" />
                      Hủy Job
                    </button>
                  )}

                  {/* Excel & Bundle Export */}
                  {activeJob.completed_items > 0 && (
                    <>
                      <button
                        type="button"
                        disabled={exportingExcel}
                        onClick={() => void handleExportJobExcel(activeJob)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/20 disabled:opacity-50"
                      >
                        <FileSpreadsheet className="h-3.5 w-3.5" />
                        {exportingExcel ? "Đang xuất..." : "Xuất Excel"}
                      </button>
                      <button
                        type="button"
                        disabled={exportingBundle}
                        onClick={() => void handleExportJobBundle(activeJob)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/20 disabled:opacity-50"
                      >
                        <FolderDown className="h-3.5 w-3.5" />
                        {exportingBundle ? "Đang đóng gói..." : "Xuất trọn gói"}
                      </button>
                    </>
                  )}

                  {window.desktopApi && (
                    <button
                      type="button"
                      onClick={() => void window.desktopApi?.revealInExplorer(activeJob.output_dir)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                      Thư mục xuất
                    </button>
                  )}
                  {onOpenContentTab && activeJob.completed_items > 0 && (
                    <button
                      type="button"
                      onClick={onOpenContentTab}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                    >
                      <Clapperboard className="h-3.5 w-3.5" />
                      Xem trong Tab Content
                    </button>
                  )}
                </div>
              </div>

              {/* Overall Progress */}
              <div>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="text-zinc-400">Tiến độ tổng Auto Pipeline</span>
                  <span className="font-semibold text-amber-300">
                    {activeJob.overall_progress_percent.toFixed(1)}%
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      activeJob.status === "completed"
                        ? "bg-emerald-500"
                        : activeJob.status === "waiting_input"
                          ? "bg-amber-500"
                          : activeJob.status === "failed"
                            ? "bg-rose-500"
                            : "bg-gradient-to-r from-amber-500 to-indigo-500"
                    }`}
                    style={{
                      width: `${Math.min(100, Math.max(0, activeJob.overall_progress_percent))}%`,
                    }}
                  />
                </div>
              </div>

              {/* Per-Reels Cards */}
              <div className="space-y-3">
                {activeJob.items.map((item) => {
                  const needsStoryInput = item.status === "waiting_story_url";
                  const needsChapterInput = item.status === "waiting_chapter_url";
                  const needsAiPrompt = item.status === "waiting_ai_prompt";
                  const isBusyItem =
                    item.status === "downloading" ||
                    item.status === "scraping_story" ||
                    item.status === "rendering" ||
                    item.status === "ripping_prompt" ||
                    item.status === "generating_ai_video" ||
                    resumingItemId === item.id;
                  const storyDraft = storyUrlDrafts[item.id] ?? "";
                  const chapterDraft = chapterUrlDrafts[item.id] ?? "";
                  const aiPromptDraft = aiPromptDrafts[item.id] ?? item.ai_prompt ?? "";
                  const aiGenerations: AutoAiGenerationVariant[] = item.ai_generations ?? [];
                  const hasFailedAiVariants = aiGenerations.some(
                    (g) => g.status === "failed" || g.status === "cancelled",
                  );
                  const showAiSection =
                    Boolean(activeJob.ai_video_enabled) ||
                    Boolean(item.ai_prompt) ||
                    aiGenerations.length > 0 ||
                    needsAiPrompt ||
                    item.status === "ripping_prompt" ||
                    item.status === "generating_ai_video";

                  return (
                    <div
                      key={item.id}
                      className={`rounded-2xl border p-4 transition ${
                        needsStoryInput || needsChapterInput || needsAiPrompt
                          ? "border-amber-500/60 bg-amber-950/15"
                          : item.status === "download_failed" || item.status === "failed"
                            ? "border-rose-500/40 bg-rose-950/10"
                            : item.status === "completed"
                              ? "border-emerald-500/35 bg-zinc-950/75"
                              : "border-zinc-800 bg-zinc-950/75"
                      }`}
                    >
                      {/* Row Top Bar */}
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-2.5">
                        <div className="flex min-w-0 flex-wrap items-center gap-2">
                          <span className="rounded bg-zinc-800 px-2 py-0.5 text-[11px] font-semibold text-zinc-200">
                            Reels #{item.index_number}
                          </span>
                          <AutoItemBadge status={item.status} />
                          <button
                            type="button"
                            onClick={() => void openInApp(item.reels_url, `Reels #${item.index_number}`)}
                            className="inline-flex max-w-[300px] items-center gap-1 truncate text-xs text-sky-300 hover:underline"
                            title={item.reels_url}
                          >
                            <ExternalLink className="h-3 w-3 shrink-0" />
                            <span className="truncate">{shortenUrl(item.reels_url, 48)}</span>
                          </button>
                        </div>
                        <span className="text-xs font-semibold text-zinc-300">
                          {Math.round(item.progress_percent)}%
                        </span>
                      </div>

                      {/* Progress Bar + Status Message */}
                      <div className="mt-2.5 space-y-1">
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                          <div
                            className={`h-full rounded-full transition-all duration-300 ${
                              item.status === "download_failed" || item.status === "failed"
                                ? "bg-rose-500"
                                : item.status === "completed"
                                  ? "bg-emerald-500"
                                  : needsStoryInput || needsChapterInput || needsAiPrompt
                                    ? "bg-amber-400"
                                    : item.status === "ripping_prompt" ||
                                        item.status === "generating_ai_video"
                                      ? "bg-violet-500"
                                      : "bg-indigo-500"
                            }`}
                            style={{ width: `${Math.min(100, Math.max(0, item.progress_percent))}%` }}
                          />
                        </div>
                        <div className="text-[11px] text-zinc-400">{item.progress_message}</div>
                        {item.error_message && (() => {
                          const diag = classifyErrorForUi(item.error_message);
                          const isCmsErr =
                            (item.total_chapters !== null &&
                              item.total_chapters > 0 &&
                              !item.first_chapter_url) ||
                            /\[lỗi đăng cms\]|cms|feji|ttc|teasy|http 401|http 403|http 422|http 500|http 502|post \/series|post \/posts|api token|đăng bài|publish/i.test(
                              item.error_message,
                            );
                          const cmsTargetDomain =
                            storyConfigQuery.data?.website_domain ||
                            storyConfigQuery.data?.api_base_url
                              ?.replace(/^https?:\/\//i, "")
                              .split("/")[0] ||
                            null;
                          const reportTargetUrl = item.story_url || item.reels_url;
                          const isUserOrResource =
                            diag.category === "user_input" || diag.category === "resource";
                          return (
                            <div
                              className={`space-y-1.5 rounded-lg border px-2.5 py-2 text-[11px] ${
                                isUserOrResource
                                  ? "border-amber-500/45 bg-amber-500/10 text-amber-100"
                                  : "border-rose-500/35 bg-rose-500/10 text-rose-200"
                              }`}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span>
                                  <strong>
                                    {diag.category === "user_input"
                                      ? "Cần kiểm tra lại dữ liệu/cấu hình:"
                                      : diag.category === "resource"
                                        ? "Cảnh báo tài nguyên máy:"
                                        : "Lỗi:"}
                                  </strong>{" "}
                                  {diag.summary}
                                </span>
                                {diag.isReportable && (
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    {reportTargetUrl && (
                                      <button
                                        type="button"
                                        disabled={quickReportMutation.isPending}
                                        onClick={() =>
                                          quickReportMutation.mutate({
                                            url: reportTargetUrl,
                                            issue_type: isCmsErr ? "cms_publish_error" : "scrape_error",
                                            cms_target_domain: isCmsErr ? cmsTargetDomain : null,
                                            source_mode: "auto",
                                            auto_item_id: item.id,
                                            story_id: item.scraped_story_id,
                                            story_title: item.story_title || item.reels_title,
                                            scraped_chapters: item.total_chapters,
                                            error_message: item.error_message,
                                          })
                                        }
                                        className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-500/50 bg-rose-500/20 px-2 py-0.5 text-[10px] font-medium text-rose-100 hover:bg-rose-500/30 disabled:opacity-50"
                                      >
                                        <Wrench className="h-2.5 w-2.5" />
                                        {quickReportMutation.isPending
                                          ? "Đang gửi..."
                                          : isCmsErr
                                            ? "Báo cáo lỗi CMS"
                                            : "Báo cáo lỗi cào"}
                                      </button>
                                    )}
                                    {onOpenSiteIssues && (
                                      <button
                                        type="button"
                                        onClick={onOpenSiteIssues}
                                        className="inline-flex shrink-0 items-center gap-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[10px] font-medium text-zinc-300 hover:bg-zinc-800"
                                      >
                                        Tab Báo lỗi →
                                      </button>
                                    )}
                                  </div>
                                )}
                              </div>
                              {diag.guidance && (
                                <div className="rounded-md bg-black/25 px-2 py-1 text-[10.5px] text-amber-200">
                                  <strong>Hướng dẫn kiểm tra:</strong> {diag.guidance}
                                </div>
                              )}
                            </div>
                          );
                        })()}
                      </div>

                      {/* 3-Column Pipeline Stages */}
                      {item.status !== "download_failed" && (
                        <div className="mt-3 grid gap-3 lg:grid-cols-3">
                          {/* Column 1: Downloaded Video + Caption */}
                          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/60 p-3">
                            <div className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                              1. Video Reels &amp; Caption gốc
                            </div>
                            <div className="flex items-start gap-2.5">
                              <button
                                type="button"
                                disabled={!item.downloaded_stream_url}
                                onClick={() => {
                                  if (
                                    item.downloaded_video_path &&
                                    item.downloaded_thumbnail_url &&
                                    item.downloaded_stream_url
                                  ) {
                                    openSingleVideo(
                                      item.downloaded_video_path,
                                      item.downloaded_filename || `Reels #${item.index_number}`,
                                      item.downloaded_thumbnail_url,
                                      item.downloaded_stream_url,
                                      item.updated_at,
                                    );
                                  }
                                }}
                                className="group/dl relative h-16 w-11 shrink-0 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950 disabled:cursor-default"
                              >
                                {item.downloaded_thumbnail_url ? (
                                  <>
                                    <img
                                      src={`${backendBaseUrl}${item.downloaded_thumbnail_url}`}
                                      alt="Reels"
                                      className="h-full w-full object-cover transition-transform group-hover/dl:scale-110"
                                    />
                                    <div className="absolute inset-0 flex items-center justify-center bg-black/35 opacity-0 transition group-hover/dl:opacity-100">
                                      <Play className="h-3.5 w-3.5 fill-white text-white" />
                                    </div>
                                  </>
                                ) : (
                                  <div className="flex h-full w-full items-center justify-center text-zinc-600">
                                    <Film className="h-4 w-4" />
                                  </div>
                                )}
                              </button>
                              <div className="min-w-0 flex-1 text-[11px]">
                                {item.reels_caption ? (
                                  <>
                                    <p
                                      className={`whitespace-pre-wrap break-words text-zinc-300 ${
                                        expandedCaptions[item.id] ? "" : "line-clamp-3"
                                      }`}
                                    >
                                      {item.reels_caption}
                                    </p>
                                    {item.reels_caption.length > 110 && (
                                      <button
                                        type="button"
                                        onClick={() =>
                                          setExpandedCaptions((p) => ({
                                            ...p,
                                            [item.id]: !p[item.id],
                                          }))
                                        }
                                        className="mt-1 text-[10px] text-indigo-400 hover:underline"
                                      >
                                        {expandedCaptions[item.id] ? "Thu gọn" : "Xem đủ caption"}
                                      </button>
                                    )}
                                  </>
                                ) : (
                                  <span className="italic text-zinc-500">
                                    {item.downloaded_video_path
                                      ? "Reels không có caption."
                                      : "Đang chờ tải..."}
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>

                          {/* Column 2: Extracted / Manual Story URL */}
                          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/60 p-3">
                            <div className="mb-2 flex items-center justify-between gap-1">
                              <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                                <Link2 className="h-3 w-3 text-amber-400" />
                                2. Link Truyện gốc
                              </span>
                              {(storyDraft || item.story_url) && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    void openInApp(
                                      storyDraft || item.story_url || "",
                                      `Kiểm tra Link Truyện #${item.index_number}`,
                                    )
                                  }
                                  className="inline-flex items-center gap-1 text-[10px] text-sky-400 hover:underline"
                                >
                                  <ExternalLink className="h-2.5 w-2.5" />
                                  Check link
                                </button>
                              )}
                            </div>

                            {needsStoryInput || needsChapterInput ? (
                              <div className="space-y-2">
                                <input
                                  type="url"
                                  value={storyDraft}
                                  onChange={(e) =>
                                    setStoryUrlDrafts((prev) => ({
                                      ...prev,
                                      [item.id]: e.target.value,
                                    }))
                                  }
                                  placeholder="Dán link truyện (VD: https://...)"
                                  className="w-full rounded-lg border border-amber-500/50 bg-zinc-950 px-2.5 py-1.5 text-[11px] text-white focus:border-amber-400 focus:outline-none"
                                />
                                <div className="flex flex-col gap-1.5">
                                  <button
                                    type="button"
                                    disabled={isBusyItem || !storyDraft.trim()}
                                    onClick={() => void handleResumeWithStoryUrl(item)}
                                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                                  >
                                    {resumingItemId === item.id ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <BookOpen className="h-3.5 w-3.5" />
                                    )}
                                    {needsChapterInput ? "Cào lại từ Link này" : "Cào truyện & Chạy tiếp"}
                                  </button>
                                  {needsStoryInput && (
                                    <button
                                      type="button"
                                      disabled={isBusyItem || scanningCommentItemId === item.id}
                                      onClick={() => void handleScanCommentForItem(item)}
                                      className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-sky-500/45 bg-sky-500/15 px-2.5 py-1.5 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                                    >
                                      {scanningCommentItemId === item.id ? (
                                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                      ) : (
                                        <MessageSquare className="h-3.5 w-3.5" />
                                      )}
                                      {scanningCommentItemId === item.id
                                        ? "Đang quét bình luận..."
                                        : "Quét link ở Comment"}
                                    </button>
                                  )}
                                </div>
                              </div>
                            ) : item.story_url ? (
                              <button
                                type="button"
                                onClick={() =>
                                  void openInApp(
                                    item.story_url!,
                                    `Link Truyện #${item.index_number}`,
                                  )
                                }
                                title={item.story_url}
                                className="block w-full truncate text-left text-xs text-sky-300 underline decoration-sky-500/40 hover:text-sky-200"
                              >
                                {shortenUrl(item.story_url, 42)}
                              </button>
                            ) : (
                              <span className="text-[11px] italic text-zinc-500">
                                Chưa trích xuất
                              </span>
                            )}
                          </div>

                          {/* Column 3: Scraped Chapter 1 Link + Chapters Count (or Manual Fallback) */}
                          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/60 p-3">
                            <div className="mb-2 flex items-center justify-between gap-1">
                              <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                                <BookOpen className="h-3 w-3 text-violet-400" />
                                3. Link Chap 1 &amp; Số chương
                              </span>
                              <div className="flex items-center gap-1.5">
                                {item.total_chapters !== null && (
                                  <span className="rounded-full bg-violet-500/20 px-1.5 py-0.5 text-[10px] font-medium text-violet-300">
                                    {item.total_chapters} chương
                                  </span>
                                )}
                                {item.story_url &&
                                  (item.total_chapters !== null || item.first_chapter_url) && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setReportDefaults({
                                          url: item.story_url ?? "",
                                          issue_type: "missing_chapters",
                                          cms_target_domain:
                                            storyConfigQuery.data?.website_domain ?? null,
                                          source_mode: "auto",
                                          story_id: item.scraped_story_id,
                                          auto_item_id: item.id,
                                          story_title: item.story_title,
                                          scraped_chapters: item.total_chapters,
                                          lockUrl: true,
                                        })
                                      }
                                      className="inline-flex items-center gap-1 rounded border border-amber-500/45 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-200 hover:bg-amber-500/25"
                                      title="Báo cáo site này cào thiếu chương để update code"
                                    >
                                      <Flag className="h-2.5 w-2.5" />
                                      Báo thiếu chương
                                    </button>
                                  )}
                              </div>
                            </div>

                            {needsChapterInput || needsStoryInput ? (
                              <div className="space-y-2">
                                <input
                                  type="url"
                                  value={chapterDraft}
                                  onChange={(e) =>
                                    setChapterUrlDrafts((prev) => ({
                                      ...prev,
                                      [item.id]: e.target.value,
                                    }))
                                  }
                                  placeholder="Hoặc nhập thẳng Link Chap 1..."
                                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-[11px] text-white focus:border-indigo-500 focus:outline-none"
                                />
                                <button
                                  type="button"
                                  disabled={isBusyItem || !chapterDraft.trim()}
                                  onClick={() => void handleResumeWithChapterUrl(item)}
                                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-indigo-500/45 bg-indigo-600/20 px-2.5 py-1.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-600/35 disabled:opacity-45"
                                >
                                  <Play className="h-3 w-3 fill-current" />
                                  {activeJobIsType2
                                    ? "Dùng Link Chap 1 & Lưu Gói Nguồn"
                                    : "Dùng Link Chap 1 & Render"}
                                </button>
                              </div>
                            ) : item.first_chapter_url ? (
                              <div className="space-y-1.5">
                                {item.story_title && (
                                  <div className="truncate text-xs font-medium text-white">
                                    {item.story_title}
                                  </div>
                                )}
                                <button
                                  type="button"
                                  onClick={() =>
                                    void openInApp(
                                      item.first_chapter_url!,
                                      `Link Chap 1 — ${item.story_title || `#${item.index_number}`}`,
                                    )
                                  }
                                  title={item.first_chapter_url}
                                  className="block w-full truncate text-left text-xs text-emerald-300 underline decoration-emerald-500/40 hover:text-emerald-200"
                                >
                                  {shortenUrl(item.first_chapter_url, 42)}
                                </button>
                              </div>
                            ) : (
                              <span className="text-[11px] italic text-zinc-500">
                                {item.status === "scraping_story"
                                  ? "Đang cào & đăng truyện..."
                                  : "Đang chờ bước cào truyện"}
                              </span>
                            )}
                          </div>
                        </div>
                      )}

                      {/* Stage 4 & 5: TTD Ripper (1 part) + Dopie AI Muse 2 Video Generation */}
                      {showAiSection && item.status !== "download_failed" && (
                        <div className="mt-3 space-y-2.5 rounded-xl border border-violet-500/35 bg-violet-950/15 p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-violet-300">
                                <Bot className="h-3.5 w-3.5" />
                                4. TTD Ripper (1 part) → Dopie Muse 2
                              </span>
                              {item.ai_prompt_source && (
                                <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                                  Nguồn:{" "}
                                  {item.ai_prompt_source === "ttd_ripper"
                                    ? "TTD Ripper"
                                    : "Nhập tay"}
                                </span>
                              )}
                            </div>

                            <div className="flex flex-wrap items-center gap-1.5">
                              {item.ai_prompt && (
                                <button
                                  type="button"
                                  onClick={() => void handleCopy(item.ai_prompt!, `aip-${item.id}`)}
                                  className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-[10px] text-zinc-300 hover:text-white"
                                >
                                  {copiedKey === `aip-${item.id}` ? (
                                    <Check className="h-3 w-3 text-emerald-400" />
                                  ) : (
                                    <Copy className="h-3 w-3" />
                                  )}
                                  Copy Prompt
                                </button>
                              )}
                              {!isBusyItem && item.content_source_id != null && (
                                <button
                                  type="button"
                                  onClick={() => void handleRetryRipPrompt(item)}
                                  className="inline-flex items-center gap-1 rounded border border-sky-500/45 bg-sky-500/15 px-2 py-1 text-[10px] font-medium text-sky-200 hover:bg-sky-500/25"
                                >
                                  <RefreshCw className="h-3 w-3" />
                                  Rip lại TTD
                                </button>
                              )}
                              {!isBusyItem && hasFailedAiVariants && (
                                <button
                                  type="button"
                                  onClick={() => void handleRetryFailedAiVariants(item)}
                                  className="inline-flex items-center gap-1 rounded border border-amber-500/50 bg-amber-500/15 px-2 py-1 text-[10px] font-semibold text-amber-200 hover:bg-amber-500/25"
                                >
                                  <RotateCcw className="h-3 w-3" />
                                  Tạo lại video lỗi
                                </button>
                              )}
                            </div>
                          </div>

                          {/* Prompt Viewer / Editor */}
                          {(needsAiPrompt || Boolean(item.ai_prompt)) && (
                            <div className="space-y-2">
                              <textarea
                                rows={needsAiPrompt ? 4 : 2}
                                value={aiPromptDraft}
                                readOnly={!needsAiPrompt && isBusyItem}
                                onChange={(e) =>
                                  setAiPromptDrafts((prev) => ({
                                    ...prev,
                                    [item.id]: e.target.value,
                                  }))
                                }
                                placeholder="Dán Prompt 1 part thủ công tại đây hoặc bấm 'Rip lại TTD' sau khi đăng nhập ttdtools.site..."
                                className={`w-full rounded-lg border bg-zinc-950 p-2 text-[11px] leading-relaxed text-zinc-100 placeholder:text-zinc-500 focus:outline-none ${
                                  needsAiPrompt
                                    ? "border-amber-500/60 focus:border-amber-400"
                                    : "border-zinc-800 focus:border-violet-500"
                                }`}
                              />
                              {(needsAiPrompt ||
                                (!isBusyItem &&
                                  aiPromptDraft.trim() !== (item.ai_prompt || "").trim())) && (
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-[10.5px] text-zinc-400">
                                    {needsAiPrompt
                                      ? "Kiểm tra/chỉnh sửa Prompt rồi bấm Tạo video Muse 2 (hoặc bấm Rip lại TTD)."
                                      : "Bạn vừa chỉnh sửa Prompt — bấm để chạy Muse 2 với Prompt mới."}
                                  </span>
                                  <button
                                    type="button"
                                    disabled={isBusyItem || !aiPromptDraft.trim()}
                                    onClick={() => void handleGenerateAiWithPrompt(item)}
                                    className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
                                  >
                                    {resumingItemId === item.id ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <Sparkles className="h-3.5 w-3.5" />
                                    )}
                                    Tạo {activeJob.ai_video_config?.videos_per_prompt ?? 1} video Muse 2
                                  </button>
                                </div>
                              )}
                            </div>
                          )}

                          {/* Generated AI Video Variants Grid */}
                          {aiGenerations.length > 0 && (
                            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                              {aiGenerations.map((v) => {
                                const isVOk = v.status === "completed";
                                const isVErr = v.status === "failed" || v.status === "cancelled";
                                return (
                                  <div
                                    key={v.variant_index}
                                    className={`flex flex-col justify-between gap-2 rounded-lg border p-2.5 text-[11px] ${
                                      isVOk
                                        ? "border-emerald-500/40 bg-emerald-950/20"
                                        : isVErr
                                          ? "border-rose-500/40 bg-rose-950/20"
                                          : "border-violet-500/35 bg-zinc-950/75"
                                    }`}
                                  >
                                    <div className="flex items-start justify-between gap-2">
                                      <div className="min-w-0">
                                        <div className="flex flex-wrap items-center gap-1.5">
                                          <span className="font-semibold text-white">
                                            Video AI #{v.variant_index}
                                          </span>
                                          <AiVariantBadge status={v.status} />
                                        </div>
                                        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-zinc-400">
                                          {v.generation_code && <span>{v.generation_code}</span>}
                                          {v.server_id && <span>· {v.server_id.toUpperCase()}</span>}
                                          {v.cost !== null && (
                                            <span className="text-amber-300">
                                              · {new Intl.NumberFormat("vi-VN").format(v.cost)}{" "}
                                              {v.currency}
                                            </span>
                                          )}
                                          {v.refunded && (
                                            <span className="rounded bg-emerald-500/20 px-1 text-emerald-300">
                                              Đã hoàn tiền
                                            </span>
                                          )}
                                        </div>
                                      </div>

                                      {v.stream_url && v.thumbnail_url && v.output_video_path && (
                                        <button
                                          type="button"
                                          onClick={() =>
                                            openSingleVideo(
                                              v.output_video_path!,
                                              v.output_filename ||
                                                `Muse 2 #${v.variant_index}`,
                                              v.thumbnail_url!,
                                              v.stream_url!,
                                              item.updated_at,
                                            )
                                          }
                                          className="inline-flex shrink-0 items-center gap-1 rounded bg-indigo-600 px-2 py-1 text-[10px] font-medium text-white hover:bg-indigo-500"
                                        >
                                          <Play className="h-2.5 w-2.5 fill-current" />
                                          Xem
                                        </button>
                                      )}
                                    </div>

                                    {!isVOk && !isVErr && (
                                      <div className="space-y-1">
                                        <div className="h-1 w-full overflow-hidden rounded-full bg-zinc-800">
                                          <div
                                            className="h-full rounded-full bg-violet-500 transition-all duration-300"
                                            style={{
                                              width: `${Math.min(100, Math.max(4, v.progress))}%`,
                                            }}
                                          />
                                        </div>
                                        <div className="text-right text-[10px] text-zinc-400">
                                          {Math.round(v.progress)}%
                                        </div>
                                      </div>
                                    )}

                                    {isVOk && v.content_item_id && (
                                      <div className="inline-flex items-center gap-1 text-[10px] font-medium text-emerald-300">
                                        <CheckCircle2 className="h-3 w-3 shrink-0" />
                                        Đã tự gắn Kho Content #{v.content_item_id}
                                      </div>
                                    )}

                                    {isVErr && v.error_message && (
                                      <div className="line-clamp-2 text-[10px] text-rose-200">
                                        {v.error_message}
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Rendered Outputs / Type 2 ContentSource + Composed Caption Preview */}
                      {(item.rendered_outputs.length > 0 ||
                        item.content_source_id != null ||
                        Boolean(item.final_caption)) && (
                        <div className="mt-3 space-y-2 border-t border-zinc-800/80 pt-3">
                          {activeJobIsType2 && item.status === "completed" && (
                            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-200">
                              <div className="flex flex-wrap items-center gap-2">
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                                <span className="font-semibold">
                                  {activeJob.ai_video_enabled
                                    ? `Kiểu 2 + Muse 2 · Đã tự gắn ${aiGenerations.filter((g) => g.status === "completed").length} video AI vào Gói Nguồn${item.content_source_id ? ` #${item.content_source_id}` : ""}`
                                    : `Kiểu 2 · Đã lưu Gói Nguồn${item.content_source_id ? ` #${item.content_source_id}` : ""} (kèm Video mẫu đối chiếu)`}
                                </span>
                                <span className="text-emerald-300/80">
                                  {activeJob.ai_video_enabled
                                    ? "· Sẵn sàng đăng bài trong Tab Content"
                                    : "· Sẵn sàng gắn 1 hoặc nhiều video trong Tab Content"}
                                </span>
                              </div>
                              {onOpenContentTab && (
                                <button
                                  type="button"
                                  onClick={onOpenContentTab}
                                  className="inline-flex shrink-0 items-center gap-1 rounded-md bg-emerald-600 px-2 py-1 text-[10px] font-semibold text-white hover:bg-emerald-500"
                                >
                                  <Clapperboard className="h-3 w-3" />
                                  {activeJob.ai_video_enabled
                                    ? "Mở Tab Content"
                                    : "Gắn Video trong Tab Content"}
                                </button>
                              )}
                            </div>
                          )}

                          {item.rendered_outputs.length > 0 && (
                            <div className="flex flex-wrap items-center gap-2">
                              {item.rendered_outputs.map((out, oIdx) => (
                                <div
                                  key={`${out.preset_id}-${oIdx}`}
                                  className={`flex items-center gap-2 rounded-xl border px-2.5 py-1.5 text-[11px] ${
                                    out.status === "completed"
                                      ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                                      : "border-rose-500/35 bg-rose-500/10 text-rose-200"
                                  }`}
                                >
                                  <span className="font-medium">{out.preset_name}</span>
                                  {out.content_item_id && (
                                    <span className="rounded bg-black/40 px-1.5 py-0.5 text-[10px]">
                                      Content #{out.content_item_id}
                                    </span>
                                  )}
                                  {out.stream_url && out.thumbnail_url && out.output_video_path && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        openSingleVideo(
                                          out.output_video_path!,
                                          out.output_filename || out.preset_name,
                                          out.thumbnail_url!,
                                          out.stream_url!,
                                          item.updated_at,
                                        )
                                      }
                                      className="inline-flex items-center gap-1 rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] text-white hover:bg-indigo-500"
                                    >
                                      <Play className="h-2.5 w-2.5 fill-current" />
                                      Xem
                                    </button>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}

                          {item.final_caption && (
                            <div className="flex items-start justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-2 text-[11px]">
                              <div className="min-w-0 flex-1">
                                <span className="text-[10px] font-semibold uppercase text-zinc-500">
                                  Caption đã lưu vào Tab Content:
                                </span>
                                <p className="mt-0.5 line-clamp-3 whitespace-pre-wrap break-words text-zinc-200">
                                  {item.final_caption}
                                </p>
                              </div>
                              <button
                                type="button"
                                onClick={() => void handleCopy(item.final_caption!, `fc-${item.id}`)}
                                className="inline-flex shrink-0 items-center gap-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-[10px] text-zinc-300 hover:text-white"
                              >
                                {copiedKey === `fc-${item.id}` ? (
                                  <Check className="h-3 w-3 text-emerald-400" />
                                ) : (
                                  <Copy className="h-3 w-3" />
                                )}
                                Copy
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Report Missing Chapters Modal */}
      {reportDefaults && (
        <ReportSiteIssueModal
          defaults={reportDefaults}
          onClose={() => setReportDefaults(null)}
          onReported={(created) => {
            setBanner({
              tone: "ok",
              text: `Đã gửi báo cáo cho site '${created.domain}' lên Google Sheets (tab Báo lỗi).`,
            });
          }}
        />
      )}

      {/* Shared Video Preview Modal */}
      {previewState && (
        <VideoPreviewModal
          videos={previewState.videos}
          currentIndex={previewState.index}
          backendBaseUrl={backendBaseUrl}
          onChangeIndex={(nextIdx) =>
            setPreviewState((prev) => (prev ? { ...prev, index: nextIdx } : null))
          }
          onClose={() => setPreviewState(null)}
        />
      )}
    </div>
  );
}

function AutoJobBadge({ status }: { status: AutoPipelineJob["status"] }) {
  const map: Record<AutoPipelineJob["status"], { label: string; cls: string }> = {
    queued: { label: "Đang chờ", cls: "border-zinc-700 bg-zinc-800 text-zinc-300" },
    running: { label: "Đang chạy tự động", cls: "border-indigo-500/40 bg-indigo-500/15 text-indigo-300" },
    pausing: { label: "Đang dừng êm...", cls: "border-amber-500/50 bg-amber-500/20 text-amber-200" },
    paused: { label: "Đã tạm dừng", cls: "border-amber-500/50 bg-amber-500/15 text-amber-300" },
    waiting_input: { label: "Cần nhập tay", cls: "border-amber-500/50 bg-amber-500/15 text-amber-300" },
    completed: { label: "Hoàn thành", cls: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" },
    partial: { label: "Hoàn thành 1 phần", cls: "border-amber-500/40 bg-amber-500/15 text-amber-300" },
    failed: { label: "Thất bại", cls: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
    cancelled: { label: "Đã hủy", cls: "border-zinc-700 bg-zinc-800/80 text-zinc-400" },
  };
  const info = map[status] ?? map.queued;
  return (
    <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${info.cls}`}>
      {info.label}
    </span>
  );
}

function AutoItemBadge({ status }: { status: AutoPipelineItem["status"] }) {
  const map: Record<AutoPipelineItem["status"], { label: string; cls: string }> = {
    pending: { label: "Đang chờ", cls: "bg-zinc-800 text-zinc-400" },
    paused: { label: "Đã tạm dừng", cls: "bg-amber-500/20 text-amber-300" },
    downloading: { label: "Đang tải Reels", cls: "bg-sky-500/20 text-sky-300" },
    download_failed: { label: "Lỗi tải (Đã dừng)", cls: "bg-rose-500/20 text-rose-300" },
    waiting_story_url: { label: "Chờ Link Truyện", cls: "bg-amber-500/20 text-amber-300" },
    scraping_story: { label: "Đang cào Truyện", cls: "bg-violet-500/20 text-violet-300" },
    waiting_chapter_url: { label: "Lỗi cào · Chờ Link Chap 1", cls: "bg-amber-500/20 text-amber-300" },
    rendering: { label: "Đang render Preset", cls: "bg-fuchsia-500/20 text-fuchsia-300" },
    ripping_prompt: { label: "Đang lấy Prompt TTD (1 part)", cls: "bg-sky-500/20 text-sky-300" },
    waiting_ai_prompt: { label: "Chờ duyệt/nhập Prompt AI", cls: "bg-amber-500/20 text-amber-300" },
    generating_ai_video: { label: "Đang tạo video Muse 2", cls: "bg-violet-500/25 text-violet-200" },
    completed: { label: "Hoàn thành", cls: "bg-emerald-500/20 text-emerald-300" },
    failed: { label: "Lỗi xử lý", cls: "bg-rose-500/20 text-rose-300" },
    cancelled: { label: "Đã hủy", cls: "bg-zinc-800 text-zinc-400" },
  };
  const info = map[status] ?? map.pending;
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${info.cls}`}>
      {info.label}
    </span>
  );
}

function AiVariantBadge({ status }: { status: AutoAiGenerationVariant["status"] }) {
  const map: Record<AutoAiGenerationVariant["status"], { label: string; cls: string }> = {
    pending: { label: "Chờ gửi", cls: "bg-zinc-800 text-zinc-400" },
    queued: { label: "Đang xếp hàng", cls: "bg-sky-500/20 text-sky-300" },
    processing: { label: "Đang tạo video", cls: "bg-violet-500/25 text-violet-200" },
    downloading: { label: "Đang tải về", cls: "bg-indigo-500/25 text-indigo-200" },
    completed: { label: "Hoàn tất", cls: "bg-emerald-500/20 text-emerald-300" },
    failed: { label: "Thất bại", cls: "bg-rose-500/20 text-rose-300" },
    cancelled: { label: "Đã hủy", cls: "bg-zinc-800 text-zinc-400" },
  };
  const info = map[status] ?? map.pending;
  return (
    <span className={`rounded px-1.5 py-0.5 text-[9.5px] font-medium ${info.cls}`}>
      {info.label}
    </span>
  );
}
