import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Flag,
  FolderOpen,
  Globe,
  Languages,
  RefreshCw,
  Send,
  Settings2,
  Square,
  Trash2,
  UploadCloud,
  Wrench,
  XCircle,
} from "lucide-react";
import {
  cancelStoryScrape,
  connectCmsMetadata,
  createStorySiteIssue,
  deleteStory,
  fetchStories,
  fetchStoryConfig,
  fetchStoryDetail,
  publishStory,
  startStoryScrape,
  unpublishStory,
  updateStoryConfig,
  verifyStoryPublication,
} from "./api";
import { fetchLicenseStatus } from "../../../license/api";
import { formatLimitLabel, TIER_BADGE_META, type LicenseTier } from "../../../license/types";
import { classifyErrorForUi } from "../../../../shared/utils/errorGuidance";
import { CmsConfigModal } from "./CmsConfigModal";
import {
  ReportSiteIssueModal,
  type ReportSiteIssueDefaults,
} from "./ReportSiteIssueModal";
import {
  formatCmsTargetBadge,
  isStoryCmsConfigured,
  type CmsMetadata,
} from "./types";

interface StoryScraperViewProps {
  onOpenIssuesTab?: () => void;
  onOpenLicenseTab?: () => void;
}

export function StoryScraperView({ onOpenIssuesTab, onOpenLicenseTab }: StoryScraperViewProps = {}) {
  const queryClient = useQueryClient();
  const [reportDefaults, setReportDefaults] = useState<ReportSiteIssueDefaults | null>(null);
  const [urlInput, setUrlInput] = useState("");
  const [translateToEn, setTranslateToEn] = useState<boolean>(true);
  const [translateTouched, setTranslateTouched] = useState(false);
  const [maxChaptersInput, setMaxChaptersInput] = useState<string>("");
  const [maxChaptersTouched, setMaxChaptersTouched] = useState(false);
  const [selectedStoryId, setSelectedStoryId] = useState<number | null>(null);
  const [activeChapterIdx, setActiveChapterIdx] = useState(0);
  const [configModalOpen, setConfigModalOpen] = useState(false);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [banner, setBanner] = useState<{ tone: "ok" | "warn" | "error"; text: string } | null>(
    null,
  );

  // CMS Publish form state
  const [cmsMeta, setCmsMeta] = useState<CmsMetadata | null>(null);
  const [publishTitle, setPublishTitle] = useState("");
  const [selectedCategoryId, setSelectedCategoryId] = useState<string>("");
  const [selectedTagIds, setSelectedTagIds] = useState<number[]>([]);
  const [publishAuthor, setPublishAuthor] = useState("");
  const [applyImageToAll, setApplyImageToAll] = useState(true);
  const [uploadImagesToCdn, setUploadImagesToCdn] = useState(true);

  const configQuery = useQuery({
    queryKey: ["story-config"],
    queryFn: fetchStoryConfig,
  });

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

  const storiesQuery = useQuery({
    queryKey: ["stories-list"],
    queryFn: () => fetchStories(50),
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      return list.some((s) => s.status === "extracting" || s.status === "publishing") ? 1500 : 12000;
    },
  });

  const licenseQuery = useQuery({
    queryKey: ["license-status"],
    queryFn: () => fetchLicenseStatus(false),
    staleTime: 20_000,
  });
  const licEnt = licenseQuery.data?.entitlements ?? null;
  const licUsage = licenseQuery.data?.usage_today ?? null;
  const licTier = (licenseQuery.data?.tier as LicenseTier) || "basic";
  const storyDailyLimit = licEnt?.stories_daily_limit ?? -1;
  const storyDailyUsed = licUsage?.stories_scraped ?? 0;
  const isStoryLimitReached = storyDailyLimit >= 0 && storyDailyUsed >= storyDailyLimit;

  const stories = storiesQuery.data ?? [];
  const activeId = selectedStoryId ?? stories[0]?.id ?? null;

  const detailQuery = useQuery({
    queryKey: ["story-detail", activeId],
    queryFn: () => fetchStoryDetail(activeId!),
    enabled: activeId !== null,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === "extracting" || st === "publishing" ? 1500 : false;
    },
  });

  const detail = detailQuery.data;

  useEffect(() => {
    if (detail) {
      setPublishTitle(detail.title);
      setActiveChapterIdx(0);
    }
  }, [detail?.id, detail?.title]);

  useEffect(() => {
    if (configQuery.data) {
      setPublishAuthor((prev) => prev || configQuery.data!.default_author || "");
      if (configQuery.data.default_category_id && !selectedCategoryId) {
        setSelectedCategoryId(String(configQuery.data.default_category_id));
      }
      if (configQuery.data.default_tag_ids.length > 0 && selectedTagIds.length === 0) {
        setSelectedTagIds(configQuery.data.default_tag_ids);
      }
      if (!translateTouched) {
        setTranslateToEn(configQuery.data.auto_translate_en);
      }
      if (!maxChaptersTouched) {
        setMaxChaptersInput(
          configQuery.data.default_max_chapters ? String(configQuery.data.default_max_chapters) : "",
        );
      }
    }
  }, [configQuery.data, translateTouched, maxChaptersTouched]);

  const invalidateStories = () => {
    void queryClient.invalidateQueries({ queryKey: ["stories-list"] });
    void queryClient.invalidateQueries({ queryKey: ["story-detail"] });
    void queryClient.invalidateQueries({ queryKey: ["story-config"] });
    void queryClient.invalidateQueries({ queryKey: ["story-site-issues"] });
  };

  const saveConfigMutation = useMutation({
    mutationFn: updateStoryConfig,
    onSuccess: () => {
      setConfigModalOpen(false);
      setCmsMeta(null);
      setBanner({ tone: "ok", text: "Đã lưu cấu hình Đăng truyện." });
      invalidateStories();
    },
  });

  const connectCmsMutation = useMutation({
    mutationFn: connectCmsMetadata,
    onSuccess: (meta) => {
      setCmsMeta(meta);
      void queryClient.invalidateQueries({ queryKey: ["story-config"] });
      setBanner({
        tone: "ok",
        text:
          meta.cms_provider === "ttc_studio"
            ? `Kết nối TTC Studio thành công: ${meta.sites.length} website con, ${meta.categories.length} danh mục.`
            : meta.cms_provider === "feji" && meta.feji_auth_mode === "login"
              ? `Đăng nhập Feji (/admin) thành công: ${meta.categories.length} danh mục, ${meta.tags.length} tags.`
              : `Kết nối CMS thành công: ${meta.categories.length} danh mục, ${meta.tags.length} tags, ${meta.series.length} series.`,
      });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const scrapeMutation = useMutation({
    mutationFn: startStoryScrape,
    onSuccess: (created) => {
      setSelectedStoryId(created.id);
      setUrlInput("");
      setBanner({ tone: "ok", text: "Đã bắt đầu cào trọn bộ truyện từ Chương 1..." });
      invalidateStories();
      void queryClient.invalidateQueries({ queryKey: ["license-status"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const cancelMutation = useMutation({
    mutationFn: cancelStoryScrape,
    onSuccess: () => {
      setBanner({ tone: "warn", text: "Đã gửi yêu cầu dừng tiến trình cào." });
      invalidateStories();
    },
  });

  const publishMutation = useMutation({
    mutationFn: ({ storyId }: { storyId: number }) =>
      publishStory(storyId, {
        title: publishTitle.trim() || undefined,
        category_id: selectedCategoryId ? Number(selectedCategoryId) : null,
        tag_ids: selectedTagIds.length > 0 ? selectedTagIds : null,
        author: publishAuthor.trim() || null,
        apply_image_to_all: applyImageToAll,
        upload_images_to_cdn: uploadImagesToCdn,
      }),
    onSuccess: (res) => {
      setBanner({
        tone: res.verified ? "ok" : "warn",
        text: res.message,
      });
      invalidateStories();
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
      invalidateStories();
    },
  });

  const verifyMutation = useMutation({
    mutationFn: verifyStoryPublication,
    onSuccess: (res) => {
      setBanner({ tone: res.verified ? "ok" : "warn", text: res.message });
      invalidateStories();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const unpublishMutation = useMutation({
    mutationFn: unpublishStory,
    onSuccess: (res) => {
      setBanner({ tone: "warn", text: res.message });
      invalidateStories();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteStoryMutation = useMutation({
    mutationFn: deleteStory,
    onSuccess: (_data, id) => {
      if (selectedStoryId === id) setSelectedStoryId(null);
      invalidateStories();
    },
  });

  const handleStartScrape = (e: React.FormEvent) => {
    e.preventDefault();
    if (!urlInput.trim()) return;
    const parsedMax = maxChaptersInput.trim() ? Number(maxChaptersInput.trim()) : null;
    const validMax =
      parsedMax !== null && Number.isFinite(parsedMax) && parsedMax >= 1
        ? Math.min(250, Math.floor(parsedMax))
        : null;
    scrapeMutation.mutate({
      url: urlInput.trim(),
      translate_to_en: translateToEn,
      max_chapters: validMax,
    });
  };

  const openUrlInApp = (url: string, title: string) => {
    if (window.desktopApi) {
      void window.desktopApi.openInAppBrowser(url, { title, width: 1080, height: 760 });
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const copyFirstChapterLink = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedUrl(true);
      window.setTimeout(() => setCopiedUrl(false), 2000);
    } catch {
      // ignore
    }
  };

  const toggleTag = (tagId: number) => {
    setSelectedTagIds((prev) =>
      prev.includes(tagId) ? prev.filter((x) => x !== tagId) : [...prev, tagId],
    );
  };

  const cfg = configQuery.data;
  const activeChapter = detail?.chapters[activeChapterIdx] ?? detail?.chapters[0] ?? null;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Đăng Truyện
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Nhập link 1 chương bất kỳ → tự tìm về Chương 1 → cào trọn bộ lưu vào{" "}
            <code className="rounded bg-zinc-800 px-1 text-zinc-300">media/story</code> → đăng tạo Series mới &amp; lấy Link Chap 1.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {licEnt && (
            <span
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium ${
                isStoryLimitReached
                  ? "border-rose-500/40 bg-rose-500/15 text-rose-200"
                  : "border-zinc-700 bg-zinc-900 text-zinc-200"
              }`}
            >
              <span>
                Hạng {TIER_BADGE_META[licTier]?.label || licTier}:{" "}
                <strong>
                  {storyDailyUsed}/{formatLimitLabel(storyDailyLimit, "truyện")}
                </strong>{" "}
                hôm nay
              </span>
              {onOpenLicenseTab && isStoryLimitReached && (
                <button
                  type="button"
                  onClick={onOpenLicenseTab}
                  className="ml-1 rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-semibold text-white hover:bg-rose-500"
                >
                  Nâng cấp
                </button>
              )}
            </span>
          )}
          <span
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium ${
              isStoryCmsConfigured(cfg)
                ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                : "border-amber-500/35 bg-amber-500/10 text-amber-200"
            }`}
          >
            {formatCmsTargetBadge(cfg)}
          </span>
          {onOpenIssuesTab && (
            <button
              type="button"
              onClick={onOpenIssuesTab}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
            >
              <Flag className="h-3.5 w-3.5 text-rose-400" />
              Mở tab Báo lỗi
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              saveConfigMutation.reset();
              setConfigModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <Settings2 className="h-3.5 w-3.5 text-indigo-400" />
            Cài đặt CMS
          </button>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : banner.tone === "warn"
                ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
                : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* Single-input Scrape Form */}
      <form
        onSubmit={handleStartScrape}
        className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-4"
      >
        <div className="flex flex-wrap gap-2">
          <input
            type="url"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            required
            placeholder="Dán link 1 chương bất kỳ của truyện (VD: https://corenews.treeiq.biz/blog/.../chapter-2)"
            className="min-w-[260px] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={!urlInput.trim() || scrapeMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <BookOpen className="h-4 w-4" />
            {scrapeMutation.isPending ? "Đang khởi tạo..." : "Cào toàn bộ truyện"}
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
          <div className="flex flex-wrap items-center gap-3">
            <span>
              Ảnh: <strong className="text-zinc-200">{cfg?.auto_download_images ? "Tự tải" : "Tắt"}</strong>
            </span>
            <label className="flex cursor-pointer items-center gap-1.5 rounded-md border border-zinc-700/80 bg-zinc-950/70 px-2 py-0.5 text-zinc-200 hover:border-indigo-500/60">
              <input
                type="checkbox"
                checked={translateToEn}
                onChange={(e) => {
                  setTranslateTouched(true);
                  setTranslateToEn(e.target.checked);
                }}
              />
              <span>
                Tự dịch sang Tiếng Anh{" "}
                <span className="text-zinc-400">
                  ({translateToEn ? "Bật · chỉ dịch khi khác EN" : "Đang tắt · giữ ngôn ngữ gốc"})
                </span>
              </span>
            </label>
            <label className="flex items-center gap-1.5 rounded-md border border-zinc-700/80 bg-zinc-950/70 px-2 py-0.5 text-zinc-200">
              <span>Giới hạn chap:</span>
              <input
                type="number"
                min={1}
                max={250}
                value={maxChaptersInput}
                onChange={(e) => {
                  setMaxChaptersTouched(true);
                  setMaxChaptersInput(e.target.value);
                }}
                placeholder="Hết"
                className="w-16 rounded border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 text-[11px] text-white placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </label>
          </div>
        </div>
      </form>

      {/* Main Split: History (Left) + Story Workspace (Right) */}
      <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
        {/* Left History */}
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
          <div className="mb-2 px-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
            Lịch sử truyện đã cào ({stories.length})
          </div>
          {stories.length === 0 ? (
            <div className="p-4 text-center text-xs text-zinc-500">
              Chưa có truyện nào. Dán link chương bất kỳ phía trên để bắt đầu.
            </div>
          ) : (
            <div className="max-h-[65vh] space-y-1.5 overflow-y-auto pr-0.5">
              {stories.map((st) => {
                const active = activeId === st.id;
                return (
                  <div
                    key={st.id}
                    className={`group rounded-lg border p-2.5 text-xs transition ${
                      active
                        ? "border-indigo-500/60 bg-indigo-500/15 text-white"
                        : "border-zinc-800/80 bg-zinc-950/60 text-zinc-300 hover:bg-zinc-900"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedStoryId(st.id)}
                      className="w-full text-left"
                    >
                      <div className="flex items-start justify-between gap-1.5">
                        <span className="line-clamp-2 font-medium">{st.title}</span>
                        <StoryStatusDot status={st.status} />
                      </div>
                      <div className="mt-1 flex items-center justify-between text-[10px] text-zinc-500">
                        <span>
                          {st.total_chapters} chương · {st.detected_language.toUpperCase()}
                        </span>
                        <span className="truncate">{st.source_domain}</span>
                      </div>
                    </button>
                    <div className="mt-1.5 flex items-center justify-between">
                      <span className="text-[10px] text-zinc-500">
                        {st.first_chapter_url ? "Đã có Link Chap 1" : st.status}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          if (window.confirm(`Xóa lịch sử truyện '${st.title}'?`)) {
                            deleteStoryMutation.mutate(st.id);
                          }
                        }}
                        className="rounded p-1 text-zinc-500 opacity-0 hover:bg-rose-500/20 hover:text-rose-300 group-hover:opacity-100"
                        title="Xóa khỏi lịch sử"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right Detail + Publish + Reader */}
        <div className="space-y-4">
          {!detail ? (
            <div className="rounded-xl border border-dashed border-zinc-800 bg-zinc-900/30 p-12 text-center text-xs text-zinc-500">
              Chọn 1 truyện ở danh sách bên trái hoặc dán link mới phía trên để bắt đầu.
            </div>
          ) : (
            <>
              {/* Extracting Progress Banner */}
              {detail.status === "extracting" && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-500/40 bg-indigo-500/10 p-3.5 text-xs text-indigo-200">
                  <div className="flex items-center gap-2">
                    <RefreshCw className="h-4 w-4 animate-spin" />
                    <span>{detail.progress_message ?? "Đang cào truyện..."}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => cancelMutation.mutate(detail.id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1 text-xs font-medium text-white hover:bg-rose-500"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    Dừng
                  </button>
                </div>
              )}

              {/* First Chapter URL Success Banner */}
              {detail.first_chapter_url && (
                <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-semibold text-emerald-300">
                      <CheckCircle2 className="h-4 w-4" />
                      <span>
                        {detail.cms_series_name
                          ? `Link Chương 1 đã đăng (Series: ${detail.cms_series_name})`
                          : `Link Chương 1 đã đăng (${detail.total_chapters} bài độc lập · có nút Next chương)`}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void copyFirstChapterLink(detail.first_chapter_url!)}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500"
                      >
                        {copiedUrl ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                        {copiedUrl ? "Đã copy!" : "Copy Link Chap 1"}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          openUrlInApp(detail.first_chapter_url!, `Chương 1 — ${detail.title}`)
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-black/30 px-3 py-1.5 font-medium text-emerald-200 hover:bg-black/50"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        Mở Chap 1 trong app
                      </button>
                      {!detail.verified && (
                        <button
                          type="button"
                          onClick={() => verifyMutation.mutate(detail.id)}
                          disabled={verifyMutation.isPending}
                          className="rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1.5 text-amber-200 hover:bg-amber-500/25"
                        >
                          Xác minh lại
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          if (
                            window.confirm(
                              "Xóa toàn bộ các chương đã đăng của truyện này trên CMS để đăng lại?",
                            )
                          ) {
                            unpublishMutation.mutate(detail.id);
                          }
                        }}
                        disabled={unpublishMutation.isPending}
                        className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-rose-300 hover:bg-rose-500/20"
                      >
                        Gỡ khỏi CMS
                      </button>
                    </div>
                  </div>
                  <div className="mt-2 break-all rounded-lg bg-black/40 px-3 py-2 font-mono text-[11px] text-emerald-200">
                    {detail.first_chapter_url}
                  </div>
                </div>
              )}

              {/* Cancelled Info Banner */}
              {detail.status === "cancelled" && !detail.error_message && (
                <div className="rounded-xl border border-zinc-700 bg-zinc-900/70 p-3 text-xs text-zinc-300">
                  {detail.progress_message || "Đã dừng tiến trình cào theo yêu cầu người dùng."}
                </div>
              )}

              {/* Error / Uncertain Alert */}
              {detail.error_message && (() => {
                const diag = classifyErrorForUi(detail.error_message);
                const isCmsErr =
                  detail.status === "uncertain" ||
                  detail.status === "verifying" ||
                  (detail.status === "ready" && detail.total_chapters > 0) ||
                  /\[lỗi đăng cms\]|cms|feji|ttc|teasy|http 401|http 403|http 422|http 500|http 502|post \/series|post \/posts|api token|đăng bài|publish/i.test(
                    detail.error_message,
                  );
                const cmsTargetDomain =
                  cfg?.website_domain ||
                  cfg?.api_base_url?.replace(/^https?:\/\//i, "").split("/")[0] ||
                  null;
                const isUserGuidance = diag.category === "user_input" || diag.category === "resource";
                return (
                  <div
                    className={`rounded-xl border p-3 text-xs ${
                      isUserGuidance
                        ? "border-amber-500/45 bg-amber-500/10 text-amber-100"
                        : "border-rose-500/35 bg-rose-500/10 text-rose-200"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div
                        className={`flex items-center gap-1.5 font-medium ${
                          isUserGuidance ? "text-amber-300" : "text-rose-300"
                        }`}
                      >
                        <AlertTriangle className="h-4 w-4" />
                        {detail.status === "uncertain"
                          ? "Trạng thái ghi CMS chưa xác định (đã khóa chống đăng trùng)"
                          : isUserGuidance
                            ? "Cần kiểm tra lại cấu hình / dữ liệu nhập"
                            : isCmsErr
                              ? "Lỗi đăng lên CMS"
                              : "Lỗi không cào được từ link truyện gốc"}
                      </div>
                      {diag.isReportable && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            disabled={quickReportMutation.isPending}
                            onClick={() =>
                              quickReportMutation.mutate({
                                url: detail.source_url,
                                issue_type: isCmsErr ? "cms_publish_error" : "scrape_error",
                                cms_target_domain: isCmsErr ? cmsTargetDomain : null,
                                source_mode: "manual",
                                story_id: detail.id,
                                story_title: detail.title,
                                parser_used: detail.parser_used,
                                scraped_chapters: detail.total_chapters,
                                error_message: detail.error_message,
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-md border border-rose-500/50 bg-rose-500/20 px-2.5 py-1 text-[11px] font-medium text-rose-100 hover:bg-rose-500/30 disabled:opacity-50"
                          >
                            <Wrench className="h-3 w-3" />
                            {quickReportMutation.isPending
                              ? "Đang gửi..."
                              : isCmsErr
                                ? "Báo cáo lỗi CMS"
                                : "Báo cáo lỗi cào"}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setReportDefaults({
                                url: detail.source_url,
                                issue_type: isCmsErr ? "cms_publish_error" : "scrape_error",
                                cms_target_domain: cmsTargetDomain,
                                source_mode: "manual",
                                story_id: detail.id,
                                story_title: detail.title,
                                parser_used: detail.parser_used,
                                scraped_chapters: detail.total_chapters,
                                error_message: detail.error_message,
                                lockUrl: true,
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] font-medium text-zinc-200 hover:bg-zinc-800"
                          >
                            Tùy chọn khác
                          </button>
                          {onOpenIssuesTab && (
                            <button
                              type="button"
                              onClick={onOpenIssuesTab}
                              className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-[11px] font-medium text-zinc-300 hover:bg-zinc-800"
                            >
                              Tab Báo lỗi →
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                    <p className="mt-1.5 whitespace-pre-wrap break-words">{diag.summary}</p>
                    {diag.guidance && (
                      <div className="mt-2 rounded-lg bg-black/25 px-2.5 py-1.5 text-[11px] text-amber-200">
                        <strong>Hướng dẫn kiểm tra:</strong> {diag.guidance}
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* Story Metadata Header */}
              <div className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
                <div className="flex items-start gap-3">
                  {detail.cover_image_url && (
                    <img
                      src={detail.cover_image_url}
                      alt=""
                      className="h-20 w-16 shrink-0 rounded-lg border border-zinc-700 object-cover"
                    />
                  )}
                  <div>
                    <h3 className="text-base font-semibold text-white">{detail.title}</h3>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
                      <span className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-200">
                        {detail.total_chapters} chương
                      </span>
                      <span className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-0.5">
                        <Globe className="h-3 w-3" />
                        Parser: {detail.parser_used}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-0.5">
                        <Languages className="h-3 w-3" />
                        {detail.detected_language.toUpperCase()}
                        {detail.was_translated ? " → EN" : " (Gốc)"}
                      </span>
                    </div>
                    {detail.output_dir && (
                      <div className="mt-1.5 break-all font-mono text-[10px] text-zinc-500">
                        {detail.output_dir}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {detail.status !== "extracting" && (
                    <button
                      type="button"
                      onClick={() =>
                        setReportDefaults({
                          url: detail.source_url,
                          issue_type: "missing_chapters",
                          cms_target_domain: cfg?.website_domain ?? null,
                          source_mode: "manual",
                          story_id: detail.id,
                          story_title: detail.title,
                          parser_used: detail.parser_used,
                          scraped_chapters: detail.total_chapters,
                          error_message: detail.error_message,
                          lockUrl: true,
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-500/45 bg-amber-500/15 px-2.5 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25"
                      title="Báo cáo site này cào thiếu chương để lưu vào danh sách cần update code"
                    >
                      <Flag className="h-3.5 w-3.5" />
                      Báo thiếu chương
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => openUrlInApp(detail.source_url, detail.title)}
                    className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Link gốc
                  </button>
                  {window.desktopApi && detail.output_dir && (
                    <button
                      type="button"
                      onClick={() => void window.desktopApi?.revealInExplorer(detail.output_dir!)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                      Mở thư mục
                    </button>
                  )}
                </div>
              </div>

              {/* Publish to CMS Card */}
              {detail.chapters.length > 0 &&
                detail.status !== "extracting" &&
                detail.status !== "published" && (
                  <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h4 className="text-sm font-semibold text-white">
                          Đăng truyện lên CMS ({formatCmsTargetBadge(cfg)})
                        </h4>
                        <p className="text-[11px] text-zinc-400">
                          {cfg?.cms_provider === "ttc_cms"
                            ? "Gộp toàn bộ chương vào 1 bài viết chuẩn TTC CMS (tự chia trang khi đọc); hỗ trợ hậu tố chống trùng slug."
                            : cfg?.cms_provider === "ttc_studio"
                              ? cfg.cms_studio_chapter_mode === "single_post"
                                ? "Đăng gộp 1 bài viết lên Website con TTC Studio."
                                : "Mặc định đăng 1 bài / 1 chương lên Website con TTC Studio và tự nối Chapter Links."
                              : cfg?.feji_auth_mode === "login"
                                ? "Đăng nhập Feji (/admin): đăng mỗi chương 1 bài độc lập (không tạo Series) và tự gắn nút Previous / Next Chapter chuyển bài ở cuối mỗi chương."
                                : "Mặc định tạo Series mới hoàn toàn; nếu trùng tên/slug đã có sẽ tự thêm hậu tố (2), -2..."}
                        </p>
                      </div>

                      <button
                        type="button"
                        onClick={() => connectCmsMutation.mutate()}
                        disabled={connectCmsMutation.isPending}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${connectCmsMutation.isPending ? "animate-spin" : ""}`}
                        />
                        {cmsMeta ? "Tải lại danh mục CMS" : "Kết nối & Tải danh mục"}
                      </button>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-3">
                      <div className={cfg?.cms_provider === "feji" && cfg?.feji_auth_mode === "login" ? "sm:col-span-3" : "sm:col-span-2"}>
                        <label className="block text-[11px] font-medium text-zinc-300">
                          {cfg?.cms_provider === "feji" && cfg?.feji_auth_mode === "login"
                            ? "Tên truyện (dùng đặt tiêu đề từng bài chương)"
                            : "Tên Series / Truyện đăng lên CMS"}
                        </label>
                        <input
                          type="text"
                          value={publishTitle}
                          onChange={(e) => setPublishTitle(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                        />
                      </div>

                      {!(cfg?.cms_provider === "feji" && cfg?.feji_auth_mode === "login") && (
                        <div>
                          <label className="block text-[11px] font-medium text-zinc-300">
                            Username tác giả (author)
                          </label>
                          <input
                            type="text"
                            value={publishAuthor}
                            onChange={(e) => setPublishAuthor(e.target.value)}
                            placeholder="Để trống = theo token"
                            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                          />
                        </div>
                      )}
                    </div>

                    {cmsMeta && (
                      <div className="grid gap-3 sm:grid-cols-2">
                        <div>
                          <label className="block text-[11px] font-medium text-zinc-300">
                            Danh mục (Category)
                          </label>
                          <select
                            value={selectedCategoryId}
                            onChange={(e) => setSelectedCategoryId(e.target.value)}
                            className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                          >
                            <option value="">Không chọn danh mục</option>
                            {cmsMeta.categories.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.name}
                              </option>
                            ))}
                          </select>
                        </div>

                        {cfg?.cms_provider === "feji" && (
                          <div>
                            <label className="block text-[11px] font-medium text-zinc-300">
                              Tags ({selectedTagIds.length} đã chọn)
                            </label>
                            <div className="mt-1 flex max-h-20 flex-wrap gap-1 overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-950 p-1.5">
                              {cmsMeta.tags.map((t) => {
                                const picked = selectedTagIds.includes(t.id);
                                return (
                                  <button
                                    key={t.id}
                                    type="button"
                                    onClick={() => toggleTag(t.id)}
                                    className={`rounded px-2 py-0.5 text-[10px] transition ${
                                      picked
                                        ? "bg-indigo-600 text-white"
                                        : "bg-zinc-800 text-zinc-400 hover:text-zinc-200"
                                    }`}
                                  >
                                    {t.name}
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                      <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-300">
                        {cfg?.cms_provider === "feji" && (
                          <>
                            <label className="flex cursor-pointer items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={applyImageToAll}
                                onChange={(e) => setApplyImageToAll(e.target.checked)}
                              />
                              <span>Gắn ảnh bìa cho mọi chương</span>
                            </label>
                            <label className="flex cursor-pointer items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={uploadImagesToCdn}
                                disabled={cfg?.feji_auth_mode !== "login" && !cfg?.has_upload_token}
                                onChange={(e) => setUploadImagesToCdn(e.target.checked)}
                              />
                              <UploadCloud className="h-3.5 w-3.5 text-sky-400" />
                              <span
                                className={
                                  cfg?.feji_auth_mode !== "login" && !cfg?.has_upload_token
                                    ? "text-zinc-500"
                                    : ""
                                }
                              >
                                {cfg?.feji_auth_mode === "login"
                                  ? "Upload ảnh lên CDN qua phiên Feji (/admin)"
                                  : `Upload ảnh lên CDN blog ${!cfg?.has_upload_token ? "(chưa nhập bsu_ token)" : ""}`}
                              </span>
                            </label>
                          </>
                        )}
                      </div>

                      <button
                        type="button"
                        disabled={
                          publishMutation.isPending ||
                          detail.status === "uncertain" ||
                          !isStoryCmsConfigured(cfg)
                        }
                        onClick={() => publishMutation.mutate({ storyId: detail.id })}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {publishMutation.isPending
                          ? "Đang đăng & xác minh..."
                          : detail.status === "verifying"
                            ? "Xác minh lại bài đã đăng"
                            : `Đăng truyện (${detail.total_chapters} chương)`}
                      </button>
                    </div>
                  </div>
                )}

              {/* Chapters Reader Preview */}
              {detail.chapters.length > 0 && (
                <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
                  <div className="flex flex-wrap items-center gap-1.5 border-b border-zinc-800 pb-3">
                    {detail.chapters.map((ch, idx) => (
                      <button
                        key={ch.id}
                        type="button"
                        onClick={() => setActiveChapterIdx(idx)}
                        className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                          idx === activeChapterIdx
                            ? "bg-indigo-600 text-white"
                            : "bg-zinc-950 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                        }`}
                      >
                        Ch.{ch.chapter_number}
                      </button>
                    ))}
                  </div>

                  {activeChapter && (
                    <div className="mt-3 max-h-96 space-y-2.5 overflow-y-auto pr-2 text-xs leading-relaxed text-zinc-300">
                      <div className="flex items-center justify-between">
                        <h4 className="text-sm font-semibold text-white">
                          {formatChapterHeading(activeChapter.chapter_number, activeChapter.title)}
                        </h4>
                        <span className="text-[11px] text-zinc-500">
                          {activeChapter.word_count} từ
                        </span>
                      </div>

                      {activeChapter.elements.map((el, i) => {
                        if (el.type === "heading") {
                          return (
                            <h5 key={i} className="pt-1 text-xs font-semibold text-indigo-300">
                              {el.text}
                            </h5>
                          );
                        }
                        if (el.type === "quote") {
                          return (
                            <blockquote
                              key={i}
                              className="border-l-2 border-indigo-500/60 pl-3 italic text-zinc-400"
                            >
                              {el.text}
                            </blockquote>
                          );
                        }
                        if (el.type === "image" && el.url) {
                          return (
                            <img
                              key={i}
                              src={el.url}
                              alt={el.alt ?? ""}
                              loading="lazy"
                              className="max-h-60 rounded-lg border border-zinc-800 object-contain"
                            />
                          );
                        }
                        return <p key={i}>{el.text}</p>;
                      })}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Report Missing Chapters / Site Issue Modal */}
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

      {/* Config Modal */}
      {configModalOpen && cfg && (
        <CmsConfigModal
          config={cfg}
          isSaving={saveConfigMutation.isPending}
          error={saveConfigMutation.error?.message ?? null}
          onClose={() => setConfigModalOpen(false)}
          onSave={(payload) => saveConfigMutation.mutate(payload)}
        />
      )}
    </div>
  );
}

function formatChapterHeading(chapterNumber: number, rawTitle: string): string {
  const cleaned = (rawTitle || "").trim();
  if (!cleaned) {
    return `Chapter ${chapterNumber}`;
  }
  if (/^(?:chapter|chương|chap|part|episode|cap[ií]tulo)\s*\d+\b/i.test(cleaned)) {
    return cleaned;
  }
  return `Chapter ${chapterNumber} — ${cleaned}`;
}

function StoryStatusDot({ status }: { status: string }) {
  if (status === "published") {
    return <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />;
  }
  if (status === "extracting" || status === "publishing") {
    return <RefreshCw className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-400" />;
  }
  if (status === "cancelled") {
    return <Square className="h-3 w-3 shrink-0 text-zinc-400" />;
  }
  if (status === "failed" || status === "uncertain") {
    return <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />;
  }
  return <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-amber-400" />;
}
