import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FolderOpen,
  Settings2,
  Trash2,
  X,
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
  const [isEditingApiToken, setIsEditingApiToken] = useState(!config.has_api_token);
  const [showApiToken, setShowApiToken] = useState(false);
  const [clearApiToken, setClearApiToken] = useState(false);
  const [uploadToken, setUploadToken] = useState("");
  const [defaultAuthor, setDefaultAuthor] = useState(config.default_author ?? "");
  const [storyOutputDir, setStoryOutputDir] = useState(config.story_output_dir);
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
      api_token: clearApiToken ? undefined : apiToken.trim() || undefined,
      clear_api_token: clearApiToken || undefined,
      upload_token: uploadToken.trim() || undefined,
      default_author: defaultAuthor.trim() || null,
      story_output_dir: storyOutputDir.trim(),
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
