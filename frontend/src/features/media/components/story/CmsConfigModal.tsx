import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FolderOpen,
  RefreshCw,
  Settings2,
  Trash2,
  X,
} from "lucide-react";
import {
  connectCmsMetadata,
  deleteSiteProfile,
  fetchSiteProfiles,
  updateStoryConfig,
} from "./api";
import {
  CMS_PROVIDER_OPTIONS,
  type CmsProvider,
  type CmsPublishStatus,
  type CmsStudioChapterMode,
  type CmsTargetSite,
  type FejiAuthMode,
  type StoryConfig,
  type StoryConfigUpdatePayload,
} from "./types";

interface CmsConfigModalProps {
  config: StoryConfig;
  isSaving: boolean;
  error: string | null;
  onClose: () => void;
  onSave: (payload: StoryConfigUpdatePayload) => void;
}

export function CmsConfigModal({
  config,
  isSaving,
  error,
  onClose,
  onSave,
}: CmsConfigModalProps) {
  const queryClient = useQueryClient();
  const [cmsProvider, setCmsProvider] = useState<CmsProvider>(config.cms_provider ?? "feji");
  const [fejiAuthMode, setFejiAuthMode] = useState<FejiAuthMode>(config.feji_auth_mode ?? "token");
  const [apiBaseUrl, setApiBaseUrl] = useState(config.api_base_url);
  const [websiteDomain, setWebsiteDomain] = useState(config.website_domain ?? "");
  const [apiToken, setApiToken] = useState("");
  const [isEditingApiToken, setIsEditingApiToken] = useState(!config.has_api_token);
  const [showApiToken, setShowApiToken] = useState(false);
  const [clearApiToken, setClearApiToken] = useState(false);
  const [uploadToken, setUploadToken] = useState("");
  const [cmsLoginEmail, setCmsLoginEmail] = useState(config.cms_login_email ?? "");
  const [cmsPassword, setCmsPassword] = useState("");
  const [isEditingPassword, setIsEditingPassword] = useState(!config.has_cms_password);
  const [showPassword, setShowPassword] = useState(false);
  const [clearPassword, setClearPassword] = useState(false);
  const [cmsTargetSiteId, setCmsTargetSiteId] = useState(config.cms_target_site_id ?? "");
  const [publishStatus, setPublishStatus] = useState<CmsPublishStatus>(
    config.cms_publish_status ?? "published",
  );
  const [studioChapterMode, setStudioChapterMode] = useState<CmsStudioChapterMode>(
    config.cms_studio_chapter_mode ?? "per_chapter_linked",
  );
  const [loadedSites, setLoadedSites] = useState<CmsTargetSite[]>([]);
  const [testStatusMsg, setTestStatusMsg] = useState<{ tone: "ok" | "error"; text: string } | null>(
    null,
  );
  const [defaultAuthor, setDefaultAuthor] = useState(config.default_author ?? "");
  const [storyOutputDir, setStoryOutputDir] = useState(config.story_output_dir);
  const [autoDownloadImages, setAutoDownloadImages] = useState(config.auto_download_images);
  const [autoTranslateEn, setAutoTranslateEn] = useState(config.auto_translate_en);
  const [defaultMaxChapters, setDefaultMaxChapters] = useState<string>(
    config.default_max_chapters ? String(config.default_max_chapters) : "",
  );

  const profilesQuery = useQuery({
    queryKey: ["story-site-profiles"],
    queryFn: fetchSiteProfiles,
  });

  const deleteProfileMutation = useMutation({
    mutationFn: deleteSiteProfile,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["story-site-profiles"] });
    },
  });

  const handlePickDir = async () => {
    if (!window.desktopApi) return;
    const picked = await window.desktopApi.selectDirectory();
    if (picked) setStoryOutputDir(picked);
  };

  const handleSelectProvider = (next: CmsProvider) => {
    setCmsProvider(next);
    setTestStatusMsg(null);
    const knownDefaults = CMS_PROVIDER_OPTIONS.map((o) => o.defaultUrl);
    const trimmed = apiBaseUrl.trim();
    const targetDef = CMS_PROVIDER_OPTIONS.find((o) => o.id === next)?.defaultUrl ?? "";
    if (!trimmed || knownDefaults.some((d) => trimmed === d || trimmed === d.replace(/\/api$/, ""))) {
      if (next === "feji" && fejiAuthMode === "login") {
        setApiBaseUrl(targetDef.replace(/\/api$/, ""));
      } else {
        setApiBaseUrl(targetDef);
      }
      if (next === "ttc_cms") setWebsiteDomain("vmstoryav.teasy.live");
      else if (next === "feji") setWebsiteDomain("vmteasyaz.feji.io");
      else if (next === "ttc_studio") setWebsiteDomain("");
    }
  };

  const handleSelectFejiAuthMode = (nextMode: FejiAuthMode) => {
    setFejiAuthMode(nextMode);
    setTestStatusMsg(null);
    const trimmed = apiBaseUrl.trim().replace(/\/+$/, "");
    if (!trimmed) {
      setApiBaseUrl(nextMode === "login" ? "https://vmteasyaz.feji.io" : "https://vmteasyaz.feji.io/api");
      return;
    }
    if (nextMode === "login") {
      setApiBaseUrl(trimmed.replace(/\/(api|admin|login)$/i, ""));
    } else if (!/\/api$/i.test(trimmed)) {
      setApiBaseUrl(`${trimmed.replace(/\/(admin|login)$/i, "")}/api`);
    }
  };

  const usesLoginSession =
    cmsProvider === "ttc_cms" ||
    cmsProvider === "ttc_studio" ||
    (cmsProvider === "feji" && fejiAuthMode === "login");

  const buildPayload = (): StoryConfigUpdatePayload => ({
    cms_provider: cmsProvider,
    feji_auth_mode: fejiAuthMode,
    api_base_url: apiBaseUrl.trim(),
    website_domain: websiteDomain.trim() || null,
    api_token: clearApiToken ? undefined : apiToken.trim() || undefined,
    clear_api_token: clearApiToken || undefined,
    upload_token: uploadToken.trim() || undefined,
    cms_login_email: cmsLoginEmail.trim() || null,
    cms_password: clearPassword ? undefined : cmsPassword.trim() || undefined,
    clear_cms_password: clearPassword || undefined,
    cms_target_site_id: cmsTargetSiteId.trim() || null,
    cms_publish_status: publishStatus,
    cms_studio_chapter_mode: studioChapterMode,
    default_author: defaultAuthor.trim() || null,
    story_output_dir: storyOutputDir.trim(),
    auto_download_images: autoDownloadImages,
    auto_translate_en: autoTranslateEn,
    ...(defaultMaxChapters.trim()
      ? {
          default_max_chapters: Math.max(1, Math.min(250, Number(defaultMaxChapters.trim()) || 1)),
          clear_default_max_chapters: false,
        }
      : { clear_default_max_chapters: true }),
  });

  const testConnectMutation = useMutation({
    mutationFn: async () => {
      const saved = await updateStoryConfig(buildPayload());
      queryClient.setQueryData(["story-config"], saved);
      return connectCmsMetadata();
    },
    onSuccess: (meta) => {
      if (meta.sites?.length) {
        setLoadedSites(meta.sites);
        const chosen = meta.selected_site_id || cmsTargetSiteId || meta.sites[0].id;
        setCmsTargetSiteId(chosen);
        const matched = meta.sites.find((s) => s.id === chosen);
        if (matched?.domain) setWebsiteDomain(matched.domain);
      }
      setCmsPassword("");
      setIsEditingPassword(false);
      void queryClient.invalidateQueries({ queryKey: ["story-config"] });
      setTestStatusMsg({
        tone: "ok",
        text:
          cmsProvider === "ttc_studio"
            ? `Đăng nhập TTC Studio OK · Tải được ${meta.sites.length} website con.`
            : cmsProvider === "feji" && fejiAuthMode === "login"
              ? `Đăng nhập Feji (/admin) OK · Tải được ${meta.categories.length} danh mục, ${meta.tags.length} tags.`
              : `Kết nối CMS OK · Tải được ${meta.categories.length} danh mục.`,
      });
    },
    onError: (err: Error) => {
      setTestStatusMsg({ tone: "error", text: err.message });
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSave(buildPayload());
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Settings2 className="h-5 w-5 text-indigo-400" />
            <h2 className="text-lg font-semibold text-white">
              Cài đặt CMS API &amp; Tùy chọn Cào Truyện
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-5">
          {/* CMS Provider & Connection Section */}
          <div className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              1. Chọn loại CMS &amp; Thông tin kết nối
            </div>

            {/* 3 Provider Tags with clear site notes */}
            <div className="grid gap-2.5 sm:grid-cols-3">
              {CMS_PROVIDER_OPTIONS.map((opt) => {
                const active = cmsProvider === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => handleSelectProvider(opt.id)}
                    className={`flex flex-col rounded-xl border p-3 text-left transition ${
                      active
                        ? "border-indigo-500 bg-indigo-500/15 text-white"
                        : "border-zinc-800 bg-zinc-900/60 text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <span className="text-xs font-semibold">{opt.label}</span>
                    <span className="mt-1 text-[10px] leading-snug text-zinc-400">
                      {opt.siteNote}
                    </span>
                  </button>
                );
              })}
            </div>

            {cmsProvider === "feji" && (
              <div className="space-y-1.5">
                <div className="text-[11px] font-medium text-zinc-300">
                  Phương thức kết nối Site Feji
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => handleSelectFejiAuthMode("token")}
                    className={`flex flex-col rounded-lg border px-3 py-2 text-left transition ${
                      fejiAuthMode === "token"
                        ? "border-indigo-500 bg-indigo-500/15 text-white"
                        : "border-zinc-800 bg-zinc-900/60 text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <span className="text-xs font-semibold">Dùng API Token</span>
                    <span className="mt-0.5 text-[10px] text-zinc-400">
                      Đăng qua Bearer Token (/api) — tạo Series &amp; đẩy batch chương
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSelectFejiAuthMode("login")}
                    className={`flex flex-col rounded-lg border px-3 py-2 text-left transition ${
                      fejiAuthMode === "login"
                        ? "border-indigo-500 bg-indigo-500/15 text-white"
                        : "border-zinc-800 bg-zinc-900/60 text-zinc-300 hover:border-zinc-700"
                    }`}
                  >
                    <span className="text-xs font-semibold">Đăng nhập tài khoản (/admin)</span>
                    <span className="mt-0.5 text-[10px] text-zinc-400">
                      Không cần token — đăng mỗi chương 1 bài &amp; tự nối Next chương
                    </span>
                  </button>
                </div>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  {cmsProvider === "feji"
                    ? fejiAuthMode === "login"
                      ? "URL Site Feji"
                      : "CMS API URL"
                    : cmsProvider === "ttc_studio"
                      ? "URL Cổng TTC Studio"
                      : "URL Site TTC CMS"}
                </label>
                <input
                  type="url"
                  value={apiBaseUrl}
                  onChange={(e) => setApiBaseUrl(e.target.value)}
                  required
                  placeholder={
                    cmsProvider === "feji" && fejiAuthMode === "login"
                      ? "https://vmteasyaz.feji.io"
                      : CMS_PROVIDER_OPTIONS.find((o) => o.id === cmsProvider)?.defaultUrl
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
                {(() => {
                  const lowUrl = apiBaseUrl.trim().toLowerCase();
                  if (!lowUrl) return null;
                  if (lowUrl.includes(".feji.io") && cmsProvider !== "feji") {
                    return (
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/45 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
                        <span>
                          URL <strong>.feji.io</strong> thuộc nền tảng <strong>Feji</strong>, không phải TTC CMS.
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            setCmsProvider("feji");
                            setFejiAuthMode("login");
                            setApiBaseUrl(apiBaseUrl.trim().replace(/^http:\/\//i, "https://").replace(/\/+$/, ""));
                          }}
                          className="rounded bg-amber-500/25 px-2 py-0.5 text-[10px] font-semibold text-amber-100 hover:bg-amber-500/40"
                        >
                          Chuyển sang Feji /admin
                        </button>
                      </div>
                    );
                  }
                  if (lowUrl.includes("cms.ttcnetwork.site") && cmsProvider !== "ttc_studio") {
                    return (
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/45 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
                        <span>
                          URL <strong>cms.ttcnetwork.site</strong> thuộc <strong>Cổng TTC Studio</strong>.
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            setCmsProvider("ttc_studio");
                            setApiBaseUrl("https://cms.ttcnetwork.site");
                          }}
                          className="rounded bg-amber-500/25 px-2 py-0.5 text-[10px] font-semibold text-amber-100 hover:bg-amber-500/40"
                        >
                          Chuyển sang TTC Studio
                        </button>
                      </div>
                    );
                  }
                  if (lowUrl.startsWith("http://")) {
                    return (
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
                        <span>Nên dùng <strong>https://</strong> để tránh lỗi redirect mất phiên đăng nhập.</span>
                        <button
                          type="button"
                          onClick={() => setApiBaseUrl(apiBaseUrl.trim().replace(/^http:\/\//i, "https://"))}
                          className="rounded bg-amber-500/25 px-2 py-0.5 text-[10px] font-semibold text-amber-100 hover:bg-amber-500/40"
                        >
                          Đổi sang https://
                        </button>
                      </div>
                    );
                  }
                  return null;
                })()}
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  {cmsProvider === "ttc_studio"
                    ? "Domain Website đích (hiển thị / báo lỗi)"
                    : "Website Domain"}
                </label>
                <input
                  type="text"
                  value={websiteDomain}
                  onChange={(e) => setWebsiteDomain(e.target.value)}
                  placeholder={
                    cmsProvider === "ttc_cms"
                      ? "vmstoryav.teasy.live"
                      : cmsProvider === "ttc_studio"
                        ? "dailydramaca.zaply.live"
                        : "vmteasyaz.feji.io"
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            {!usesLoginSession ? (
              <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="block text-xs font-medium text-zinc-300">
                    CMS API Token{" "}
                    {config.has_api_token && config.masked_api_token ? (
                      <span className="ml-1 inline-flex items-center rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-300">
                        (Đã lưu: {config.masked_api_token})
                      </span>
                    ) : (
                      <span className="ml-1 text-[11px] text-amber-300">(Chưa cấu hình)</span>
                    )}
                  </label>
                  {config.has_api_token && !clearApiToken && (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setIsEditingApiToken((prev) => !prev);
                          if (isEditingApiToken) {
                            setApiToken("");
                          }
                        }}
                        className="text-[11px] font-medium text-indigo-300 hover:text-indigo-200 hover:underline"
                      >
                        {isEditingApiToken ? "Hủy chỉnh sửa" : "Chỉnh sửa"}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setClearApiToken(true);
                          setIsEditingApiToken(false);
                          setApiToken("");
                        }}
                        className="text-[11px] font-medium text-rose-300 hover:text-rose-200 hover:underline"
                      >
                        Xóa token
                      </button>
                    </div>
                  )}
                </div>

                {clearApiToken ? (
                  <div className="mt-1.5 flex items-center justify-between rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                    <span>Token hiện tại sẽ bị xóa khi bấm Lưu cấu hình.</span>
                    <button
                      type="button"
                      onClick={() => setClearApiToken(false)}
                      className="font-medium text-amber-100 underline hover:text-white"
                    >
                      Hoàn tác
                    </button>
                  </div>
                ) : isEditingApiToken ? (
                  <div className="mt-1 flex items-center gap-1.5">
                    <input
                      type={showApiToken ? "text" : "password"}
                      value={apiToken}
                      onChange={(e) => setApiToken(e.target.value)}
                      placeholder={
                        config.has_api_token
                          ? "Nhập CMS API Token mới (hoặc để trống để giữ nguyên)..."
                          : "Dán Bearer API Token..."
                      }
                      className="w-full rounded-lg border border-indigo-500/60 bg-zinc-900 px-3 py-2 font-mono text-xs text-white focus:border-indigo-400 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowApiToken((prev) => !prev)}
                      className="shrink-0 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-2 text-[11px] font-medium text-zinc-200 hover:bg-zinc-700"
                    >
                      {showApiToken ? "Ẩn" : "Hiện"}
                    </button>
                  </div>
                ) : (
                  <div className="mt-1 flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/80 px-3 py-2 font-mono text-xs text-zinc-300">
                    <span>{config.masked_api_token || "••••••••"}</span>
                    <button
                      type="button"
                      onClick={() => setIsEditingApiToken(true)}
                      className="font-sans text-[11px] font-medium text-indigo-300 hover:text-indigo-200"
                    >
                      Đổi token
                    </button>
                  </div>
                )}
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  CDN Upload Token bsu_... (tùy chọn){" "}
                  {config.has_upload_token && `(${config.masked_upload_token})`}
                </label>
                <input
                  type="password"
                  value={uploadToken}
                  onChange={(e) => setUploadToken(e.target.value)}
                  placeholder={
                    config.has_upload_token
                      ? "Để trống để giữ nguyên bsu_ token..."
                      : "bsu_... (upload ảnh lên storage.igallery.blog)"
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>
            ) : (
              <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-3.5">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-medium text-zinc-300">
                      {cmsProvider === "feji"
                        ? "Tài khoản / Email đăng nhập Feji (/admin)"
                        : cmsProvider === "ttc_studio"
                          ? "Email đăng nhập TTC Studio"
                          : "Email đăng nhập TTC CMS (/admin)"}
                    </label>
                    <input
                      type={cmsProvider === "feji" ? "text" : "email"}
                      value={cmsLoginEmail}
                      onChange={(e) => setCmsLoginEmail(e.target.value)}
                      placeholder={
                        cmsProvider === "feji"
                          ? "vd: admin hoặc email@domain.com"
                          : cmsProvider === "ttc_studio"
                            ? "vd: nghiep6688@ttcnetwork.site"
                            : "vd: vinhmai@teasy.live"
                      }
                      className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                    />
                  </div>

                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="block text-xs font-medium text-zinc-300">
                        Mật khẩu đăng nhập{" "}
                        {config.has_cms_password && config.masked_cms_password ? (
                          <span className="ml-1 inline-flex items-center rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                            (Đã lưu: {config.masked_cms_password})
                          </span>
                        ) : (
                          <span className="ml-1 text-[10px] text-amber-300">(Chưa lưu)</span>
                        )}
                      </label>
                      {config.has_cms_password && !clearPassword && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setIsEditingPassword((prev) => !prev);
                              if (isEditingPassword) setCmsPassword("");
                            }}
                            className="text-[11px] font-medium text-indigo-300 hover:underline"
                          >
                            {isEditingPassword ? "Hủy" : "Chỉnh sửa"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setClearPassword(true);
                              setIsEditingPassword(false);
                              setCmsPassword("");
                            }}
                            className="text-[11px] font-medium text-rose-300 hover:underline"
                          >
                            Xóa mật khẩu
                          </button>
                        </div>
                      )}
                    </div>

                    {clearPassword ? (
                      <div className="mt-1 flex items-center justify-between rounded-lg border border-amber-500/40 bg-amber-950/30 px-2.5 py-1.5 text-[11px] text-amber-200">
                        <span>Mật khẩu sẽ bị xóa khi bấm Lưu.</span>
                        <button
                          type="button"
                          onClick={() => setClearPassword(false)}
                          className="underline"
                        >
                          Hoàn tác
                        </button>
                      </div>
                    ) : isEditingPassword ? (
                      <div className="mt-1 flex items-center gap-1.5">
                        <input
                          type={showPassword ? "text" : "password"}
                          value={cmsPassword}
                          onChange={(e) => setCmsPassword(e.target.value)}
                          placeholder="Nhập mật khẩu đăng nhập..."
                          className="w-full rounded-lg border border-indigo-500/60 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-400 focus:outline-none"
                        />
                        <button
                          type="button"
                          onClick={() => setShowPassword((p) => !p)}
                          className="shrink-0 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-2 text-[11px] text-zinc-200 hover:bg-zinc-700"
                        >
                          {showPassword ? "Ẩn" : "Hiện"}
                        </button>
                      </div>
                    ) : (
                      <div className="mt-1 flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/80 px-3 py-2 font-mono text-xs text-zinc-300">
                        <span>{config.masked_cms_password || "••••••••"}</span>
                        <button
                          type="button"
                          onClick={() => setIsEditingPassword(true)}
                          className="font-sans text-[11px] text-indigo-300 hover:underline"
                        >
                          Đổi mật khẩu
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                {cmsProvider === "feji" && fejiAuthMode === "login" && (
                  <p className="rounded-lg border border-indigo-500/25 bg-indigo-500/10 px-3 py-2 text-[11px] text-indigo-200">
                    Chế độ đăng nhập trực tiếp Feji: tự đăng nhập qua <code className="rounded bg-black/30 px-1">/login</code>, đăng <strong>mỗi chương 1 bài viết riêng</strong> và tự nối liên kết <strong>Previous / Next Chapter</strong> (upload ảnh trực tiếp không cần bsu_ token).
                  </p>
                )}

                {cmsProvider === "ttc_studio" && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label className="block text-xs font-medium text-zinc-300">
                        Website đích trên TTC Studio
                      </label>
                      {loadedSites.length > 0 ? (
                        <select
                          value={cmsTargetSiteId}
                          onChange={(e) => {
                            const id = e.target.value;
                            setCmsTargetSiteId(id);
                            const m = loadedSites.find((s) => s.id === id);
                            if (m?.domain) setWebsiteDomain(m.domain);
                          }}
                          className="mt-1 w-full rounded-lg border border-indigo-500/50 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-400 focus:outline-none"
                        >
                          {loadedSites.map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          type="text"
                          value={cmsTargetSiteId}
                          onChange={(e) => setCmsTargetSiteId(e.target.value)}
                          placeholder="VD: 34 (bấm Kết nối để tự tải danh sách site)"
                          className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                        />
                      )}
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-zinc-300">
                        Chế độ đăng nhiều chương (TTC Studio)
                      </label>
                      <select
                        value={studioChapterMode}
                        onChange={(e) =>
                          setStudioChapterMode(e.target.value as CmsStudioChapterMode)
                        }
                        className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                      >
                        <option value="per_chapter_linked">
                          1 bài / 1 chương + Tự nối Chapter Links (Mặc định)
                        </option>
                        <option value="single_post">
                          Gộp 1 bài duy nhất (chỉ truyện ≤ 185k ký tự)
                        </option>
                      </select>
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <div className="flex items-center gap-2">
                    <label className="text-xs font-medium text-zinc-300">Trạng thái khi đăng:</label>
                    <select
                      value={publishStatus}
                      onChange={(e) => setPublishStatus(e.target.value as CmsPublishStatus)}
                      className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                    >
                      <option value="published">PUBLISHED — Công khai &amp; lấy link ngay</option>
                      <option value="draft">DRAFT — Lưu nháp</option>
                    </select>
                  </div>

                  <button
                    type="button"
                    disabled={testConnectMutation.isPending}
                    onClick={() => testConnectMutation.mutate()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${testConnectMutation.isPending ? "animate-spin" : ""}`}
                    />
                    {cmsProvider === "ttc_studio"
                      ? "Lưu & Tải danh sách Website"
                      : "Lưu & Kiểm tra đăng nhập"}
                  </button>
                </div>

                {testStatusMsg && (
                  <div
                    className={`rounded-lg border px-3 py-2 text-xs ${
                      testStatusMsg.tone === "ok"
                        ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                        : "border-rose-500/35 bg-rose-500/10 text-rose-200"
                    }`}
                  >
                    {testStatusMsg.text}
                  </div>
                )}
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Username tác giả mặc định (author)
                </label>
                <input
                  type="text"
                  value={defaultAuthor}
                  onChange={(e) => setDefaultAuthor(e.target.value)}
                  placeholder="VD: admin_username"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Thư mục lưu truyện (media/story)
                </label>
                <div className="mt-1 flex gap-1.5">
                  <input
                    type="text"
                    value={storyOutputDir}
                    onChange={(e) => setStoryOutputDir(e.target.value)}
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-2 font-mono text-[11px] text-white focus:border-indigo-500 focus:outline-none"
                  />
                  {window.desktopApi && (
                    <button
                      type="button"
                      onClick={() => void handlePickDir()}
                      className="shrink-0 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 text-zinc-200 hover:bg-zinc-700"
                      title="Chọn thư mục Windows"
                    >
                      <FolderOpen className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Scraping Defaults */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-indigo-300">
              2. Tùy chọn cào &amp; dịch truyện
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5 text-xs text-zinc-200">
                <input
                  type="checkbox"
                  checked={autoDownloadImages}
                  onChange={(e) => setAutoDownloadImages(e.target.checked)}
                />
                <span>Mặc định tải ảnh về media/story</span>
              </label>

              <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5 text-xs text-zinc-200">
                <input
                  type="checkbox"
                  checked={autoTranslateEn}
                  onChange={(e) => setAutoTranslateEn(e.target.checked)}
                />
                <span>Tự dịch sang Tiếng Anh (chỉ khi khác EN)</span>
              </label>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5">
              <div>
                <div className="text-xs font-medium text-zinc-200">
                  Giới hạn số chương cào mặc định
                </div>
                <div className="text-[11px] text-zinc-500">
                  Để trống = cào hết toàn bộ truyện (tối đa 250 chương). Có thể thay đổi nhanh ở từng lần cào hoặc Auto Pipeline.
                </div>
              </div>
              <input
                type="number"
                min={1}
                max={250}
                value={defaultMaxChapters}
                onChange={(e) => setDefaultMaxChapters(e.target.value)}
                placeholder="Không giới hạn"
                className="w-36 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-white placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {/* Learned Site Profiles */}
          {(profilesQuery.data ?? []).length > 0 && (
            <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                3. Hồ sơ trang web đã lưu ({profilesQuery.data?.length})
              </div>
              <div className="space-y-1.5">
                {(profilesQuery.data ?? []).map((prof) => (
                  <div
                    key={prof.id}
                    className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-medium text-zinc-100">{prof.domain}</span>
                      <span className="ml-2 text-[10px] text-zinc-500">
                        Học lúc {new Date(prof.updated_at).toLocaleString("vi-VN")}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => deleteProfileMutation.mutate(prof.id)}
                      title="Xóa công thức để AI học lại lần sau"
                      className="rounded p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {isSaving ? "Đang lưu..." : "Lưu cấu hình"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
