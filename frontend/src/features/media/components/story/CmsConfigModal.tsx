import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  FolderOpen,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { deleteSiteProfile, fetchSiteProfiles } from "./api";
import type { StoryConfig, StoryConfigUpdatePayload } from "./types";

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
  const [apiBaseUrl, setApiBaseUrl] = useState(config.api_base_url);
  const [websiteDomain, setWebsiteDomain] = useState(config.website_domain ?? "");
  const [apiToken, setApiToken] = useState("");
  const [uploadToken, setUploadToken] = useState("");
  const [defaultAuthor, setDefaultAuthor] = useState(config.default_author ?? "");
  const [storyOutputDir, setStoryOutputDir] = useState(config.story_output_dir);
  const [aiEnabled, setAiEnabled] = useState(config.ai_enabled);
  const [agyModel, setAgyModel] = useState(config.agy_model ?? "");
  const [autoDownloadImages, setAutoDownloadImages] = useState(config.auto_download_images);
  const [autoTranslateEn, setAutoTranslateEn] = useState(config.auto_translate_en);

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

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSave({
      api_base_url: apiBaseUrl.trim(),
      website_domain: websiteDomain.trim() || null,
      api_token: apiToken.trim() || undefined,
      upload_token: uploadToken.trim() || undefined,
      default_author: defaultAuthor.trim() || null,
      story_output_dir: storyOutputDir.trim(),
      ai_enabled: aiEnabled,
      agy_model: agyModel.trim() || null,
      auto_download_images: autoDownloadImages,
      auto_translate_en: autoTranslateEn,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Settings2 className="h-5 w-5 text-indigo-400" />
            <h2 className="text-lg font-semibold text-white">
              Cài đặt CMS API, Lưu trữ &amp; Antigravity CLI (agy)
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
          {/* CMS API Section */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              1. Kết nối Blog CMS API
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-zinc-300">CMS API URL</label>
                <input
                  type="url"
                  value={apiBaseUrl}
                  onChange={(e) => setApiBaseUrl(e.target.value)}
                  required
                  placeholder="https://vmteasyaz.feji.io/api"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Website Domain (cho upload ảnh CDN)
                </label>
                <input
                  type="text"
                  value={websiteDomain}
                  onChange={(e) => setWebsiteDomain(e.target.value)}
                  placeholder="vmteasyaz.feji.io"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  CMS API Token {config.has_api_token && `(Đã lưu: ${config.masked_api_token})`}
                </label>
                <input
                  type="password"
                  value={apiToken}
                  onChange={(e) => setApiToken(e.target.value)}
                  placeholder={
                    config.has_api_token
                      ? "Để trống để giữ nguyên token đã lưu..."
                      : "Dán Bearer API Token..."
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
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

            <div className="flex items-center gap-1.5 text-[11px] text-emerald-400/90">
              <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
              <span>
                Cả CMS API Token và CDN Upload Token được mã hóa cục bộ qua Windows Credential Manager.
              </span>
            </div>
          </div>

          {/* Antigravity CLI (agy) & Scraping Defaults */}
          <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-300">
                <Sparkles className="h-3.5 w-3.5" />
                2. Antigravity CLI (agy) &amp; Tùy chọn cào
              </div>
              {config.agy_status.available ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" />
                  agy {config.agy_status.version ?? "OK"} Sẵn sàng
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-[11px] font-medium text-rose-300">
                  <XCircle className="h-3 w-3" />
                  Chưa tìm thấy agy
                </span>
              )}
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 text-xs">
                <input
                  type="checkbox"
                  checked={aiEnabled}
                  onChange={(e) => setAiEnabled(e.target.checked)}
                  className="mt-0.5"
                />
                <div>
                  <div className="font-medium text-zinc-100">Bật AI Hybrid (agy)</div>
                  <div className="text-[11px] text-zinc-400">
                    Tự học Site Recipe 1 lần cho domain mới &amp; cứu chương lỗi.
                  </div>
                </div>
              </label>

              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Model cho agy CLI (tùy chọn)
                </label>
                <input
                  type="text"
                  value={agyModel}
                  onChange={(e) => setAgyModel(e.target.value)}
                  placeholder="Để trống = mặc định của agy (hoặc flash)"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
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
          </div>

          {/* Learned Site Profiles */}
          {(profilesQuery.data ?? []).length > 0 && (
            <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                3. Công thức trang web đã học bằng AI ({profilesQuery.data?.length})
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
