import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Code2,
  Download,
  Film,
  Folder,
  FolderCog,
  FolderPlus,
  Layers,
  Palette,
  Sliders,
  Trash2,
  Wand2,
} from "lucide-react";
import {
  VideoListBrowser,
  createMediaFolder,
  deleteMediaFolder,
  fetchMediaFolders,
  fetchMediaSettings,
  formatFileSize,
  updateMediaSettings,
} from "../../shared/components/media";
import { useLicenseGate } from "../license/useLicenseGate";
import { MediaApiDocsView } from "./components/MediaApiDocsView";
import { ReelsDownloaderView } from "./components/ReelsDownloaderView";
import { StoryScraperView } from "./components/story/StoryScraperView";
import { AutoPipelineRunner } from "./components/studio/AutoPipelineRunner";
import { BatchPresetRunner } from "./components/studio/BatchPresetRunner";
import { CapcutFilterGallery } from "./components/studio/CapcutFilterGallery";
import { VideoStudioEditorView } from "./components/studio/VideoStudioEditorView";

type StudioSection =
  | { kind: "folder"; folderId: number }
  | { kind: "dir_path"; dirPath: string }
  | { kind: "reels_downloader" }
  | { kind: "story_scraper"; tab?: "scraper" | "site_issues" }
  | { kind: "capcut_filters" }
  | { kind: "studio_editor" }
  | { kind: "batch_option1" }
  | { kind: "auto_option2" }
  | { kind: "api_docs" };

// Ẩn tab API Media trên UI chuẩn. Option 1 · Render Hàng Loạt chỉ mở ở Bản Full (hasFullFeatures).
const SHOW_API_DOCS = false;

interface MediaStudioModuleProps {
  hasFullFeatures?: boolean;
  onOpenContentTab?: () => void;
  onOpenSettingsTab?: () => void;
  onOpenIssuesTab?: () => void;
  onOpenLicenseTab?: () => void;
}

export function MediaStudioModule({
  hasFullFeatures: hasFullFeaturesProp,
  onOpenContentTab,
  onOpenSettingsTab,
  onOpenIssuesTab,
  onOpenLicenseTab,
}: MediaStudioModuleProps = {}) {
  const queryClient = useQueryClient();
  const licenseGate = useLicenseGate();
  const hasFullFeatures = hasFullFeaturesProp ?? licenseGate.hasFullFeatures;
  const [section, setSection] = useState<StudioSection>({ kind: "auto_option2" });
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    if (!hasFullFeatures && section.kind === "batch_option1") {
      setSection({ kind: "auto_option2" });
    }
  }, [hasFullFeatures, section.kind]);

  const foldersQuery = useQuery({
    queryKey: ["media-folders"],
    queryFn: fetchMediaFolders,
  });

  const settingsQuery = useQuery({
    queryKey: ["media-settings"],
    queryFn: fetchMediaSettings,
  });

  const folders = foldersQuery.data ?? [];

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["media-folders"] });
    void queryClient.invalidateQueries({ queryKey: ["media-settings"] });
    void queryClient.invalidateQueries({ queryKey: ["media-videos"] });
  };

  const changeReelsDirMutation = useMutation({
    mutationFn: (dir: string) => updateMediaSettings({ reels_download_dir: dir }),
    onSuccess: (cfg) => {
      setBanner({
        tone: "ok",
        text: `Đã đổi thư mục lưu reels_download sang: ${cfg.reels_download_dir}`,
      });
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const addFolderMutation = useMutation({
    mutationFn: ({ name, dirPath }: { name: string; dirPath: string }) =>
      createMediaFolder(name, dirPath, { reuseExisting: true }),
    onSuccess: (created) => {
      setSection({ kind: "folder", folderId: created.id });
      setBanner({
        tone: "ok",
        text: `Đã mở thư mục '${created.name}' (${created.dir_path}) trong Media Studio.`,
      });
      invalidate();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const removeFolderMutation = useMutation({
    mutationFn: deleteMediaFolder,
    onSuccess: () => {
      const defaultReels = folders.find((f) => f.slug === "reels_download");
      if (defaultReels) setSection({ kind: "folder", folderId: defaultReels.id });
      invalidate();
    },
  });

  const handlePickReelsDir = async () => {
    if (!window.desktopApi) {
      const manual = window.prompt(
        "Nhập đường dẫn thư mục lưu reels_download:",
        settingsQuery.data?.reels_download_dir ?? "",
      );
      if (manual?.trim()) changeReelsDirMutation.mutate(manual.trim());
      return;
    }
    const picked = await window.desktopApi.selectDirectory({
      title: "Chọn thư mục lưu reels_download",
      defaultPath: settingsQuery.data?.reels_download_dir,
    });
    if (picked) {
      changeReelsDirMutation.mutate(picked);
    }
  };

  const handleAddCustomFolder = async () => {
    let picked: string | null = null;
    if (window.desktopApi) {
      picked = await window.desktopApi.selectDirectory({
        title: "Chọn thư mục chứa video trên máy",
        defaultPath: activeFolder?.dir_path ?? settingsQuery.data?.reels_download_dir,
      });
    } else {
      picked = window.prompt("Nhập đường dẫn thư mục video trên máy:");
    }
    if (!picked?.trim()) return;
    const cleaned = picked.trim();
    const defaultName = cleaned.split(/[\\/]/).filter(Boolean).pop() ?? cleaned;
    // Note: Electron does NOT support window.prompt(); derive display name directly on Desktop.
    const finalName = window.desktopApi
      ? defaultName
      : (window.prompt("Đặt tên hiển thị cho thư mục trong Media Studio:", defaultName) ?? "").trim();
    if (!finalName) return;
    addFolderMutation.mutate({ name: finalName, dirPath: cleaned });
  };

  const handleOpenFolderFromDownloader = (dirPath?: string) => {
    if (dirPath) {
      const matched = folders.find((f) => f.dir_path.toLowerCase() === dirPath.toLowerCase());
      if (matched) {
        setSection({ kind: "folder", folderId: matched.id });
      } else {
        setSection({ kind: "dir_path", dirPath });
      }
      return;
    }
    const defaultReels = folders.find((f) => f.slug === "reels_download") ?? folders[0];
    if (defaultReels) {
      setSection({ kind: "folder", folderId: defaultReels.id });
    }
  };

  const activeFolder =
    section?.kind === "folder" ? folders.find((f) => f.id === section.folderId) ?? null : null;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">Media Studio</h1>
          <p className="mt-1 text-sm text-zinc-400">
            Kho quản lý video cục bộ (xem frame đầu, hover zoom, trình phát preview dùng chung) và công cụ tải Reels chất lượng cao nhất.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setSection({ kind: "studio_editor" })}
            className="inline-flex items-center gap-1.5 rounded-lg bg-fuchsia-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-fuchsia-500"
          >
            <Sliders className="h-4 w-4" />
            Canvas &amp; Preset
          </button>
          {hasFullFeatures && (
            <button
              type="button"
              onClick={() => setSection({ kind: "batch_option1" })}
              className="inline-flex items-center gap-1.5 rounded-lg bg-pink-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-pink-500"
            >
              <Layers className="h-4 w-4" />
              Option 1 · Render Hàng Loạt
            </button>
          )}
          <button
            type="button"
            onClick={() => setSection({ kind: "auto_option2" })}
            className="inline-flex items-center gap-1.5 rounded-lg bg-orange-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-orange-500"
          >
            <Wand2 className="h-4 w-4" />
            Option 2 · Auto Reels
          </button>
          <button
            type="button"
            onClick={() => setSection({ kind: "capcut_filters" })}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-amber-500"
          >
            <Palette className="h-4 w-4" />
            Kho Filter CapCut
          </button>
          <button
            type="button"
            onClick={() => setSection({ kind: "story_scraper" })}
            className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-violet-500"
          >
            <BookOpen className="h-4 w-4" />
            Đăng Truyện
          </button>
          <button
            type="button"
            onClick={() => setSection({ kind: "reels_downloader" })}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-500"
          >
            <Download className="h-4 w-4" />
            Tải Reels Facebook
          </button>
          {SHOW_API_DOCS && (
            <button
              type="button"
              onClick={() => setSection({ kind: "api_docs" })}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-sky-500"
            >
              <Code2 className="h-4 w-4" />
              API Media
            </button>
          )}
          <button
            type="button"
            onClick={() => void handlePickReelsDir()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <FolderCog className="h-4 w-4 text-indigo-400" />
            Đổi nơi lưu reels_download
          </button>
          <button
            type="button"
            onClick={() => void handleAddCustomFolder()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            <FolderPlus className="h-4 w-4" />
            Gắn thư mục video
          </button>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
        {/* Left Navigation inside Media Studio */}
        <div className="space-y-4">
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
            <div className="mb-2 flex items-center justify-between px-1">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                Thư viện Video ({folders.length})
              </span>
              <button
                type="button"
                onClick={() => void handleAddCustomFolder()}
                className="text-xs text-indigo-400 hover:text-indigo-300"
              >
                + Thêm
              </button>
            </div>

            <div className="space-y-1">
              {folders.map((folder) => {
                const active =
                  section?.kind === "folder" && section.folderId === folder.id;
                return (
                  <div
                    key={folder.id}
                    className={`group flex items-center justify-between rounded-lg px-2.5 py-2 text-xs transition ${
                      active
                        ? "bg-indigo-600/20 text-indigo-200"
                        : "text-zinc-300 hover:bg-zinc-800/70"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setSection({ kind: "folder", folderId: folder.id })}
                      className="flex min-w-0 flex-1 items-center gap-2 text-left"
                    >
                      <Folder className="h-4 w-4 shrink-0 text-indigo-400" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium">{folder.name}</div>
                        <div className="text-[10px] text-zinc-500">
                          {folder.video_count} video · {formatFileSize(folder.total_size_bytes)}
                        </div>
                      </div>
                    </button>

                    {!folder.is_system && (
                      <button
                        type="button"
                        onClick={() => {
                          if (
                            window.confirm(
                              `Gỡ thư mục '${folder.name}' khỏi danh sách? (Không xóa file trên ổ cứng)`,
                            )
                          ) {
                            removeFolderMutation.mutate(folder.id);
                          }
                        }}
                        title="Gỡ khỏi danh sách"
                        className="rounded p-1 text-zinc-500 opacity-0 hover:bg-rose-500/20 hover:text-rose-300 group-hover:opacity-100"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
            <div className="mb-2 px-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
              Công cụ Media
            </div>
            <div className="space-y-1">
              <button
                type="button"
                onClick={() => setSection({ kind: "reels_downloader" })}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                  section?.kind === "reels_downloader"
                    ? "bg-emerald-600/20 text-emerald-200"
                    : "text-zinc-300 hover:bg-zinc-800/70"
                }`}
              >
                <span className="flex items-center gap-2">
                  <Download className="h-4 w-4 text-emerald-400" />
                  <span>Tải Reels Facebook</span>
                </span>
              </button>
              <button
                type="button"
                onClick={() => setSection({ kind: "story_scraper" })}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                  section?.kind === "story_scraper"
                    ? "bg-violet-600/20 text-violet-200"
                    : "text-zinc-300 hover:bg-zinc-800/70"
                }`}
              >
                <span className="flex items-center gap-2">
                  <BookOpen className="h-4 w-4 text-violet-400" />
                  <span>Đăng Truyện</span>
                </span>
              </button>
              <button
                type="button"
                onClick={() => setSection({ kind: "studio_editor" })}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                  section?.kind === "studio_editor"
                    ? "bg-fuchsia-600/20 text-fuchsia-200"
                    : "text-zinc-300 hover:bg-zinc-800/70"
                }`}
              >
                <span className="flex items-center gap-2">
                  <Sliders className="h-4 w-4 text-fuchsia-400" />
                  <span>Canvas &amp; Preset Editor</span>
                </span>
              </button>
              {hasFullFeatures && (
                <button
                  type="button"
                  onClick={() => setSection({ kind: "batch_option1" })}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    section?.kind === "batch_option1"
                      ? "bg-pink-600/20 text-pink-200"
                      : "text-zinc-300 hover:bg-zinc-800/70"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <Layers className="h-4 w-4 text-pink-400" />
                    <span>Option 1 · Render Hàng Loạt</span>
                  </span>
                </button>
              )}
              <button
                type="button"
                onClick={() => setSection({ kind: "auto_option2" })}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                  section?.kind === "auto_option2"
                    ? "bg-orange-600/20 text-orange-200"
                    : "text-zinc-300 hover:bg-zinc-800/70"
                }`}
              >
                <span className="flex items-center gap-2">
                  <Wand2 className="h-4 w-4 text-orange-400" />
                  <span>Option 2 · Auto Reels → Content</span>
                </span>
              </button>
              <button
                type="button"
                onClick={() => setSection({ kind: "capcut_filters" })}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                  section?.kind === "capcut_filters"
                    ? "bg-amber-600/20 text-amber-200"
                    : "text-zinc-300 hover:bg-zinc-800/70"
                }`}
              >
                <span className="flex items-center gap-2">
                  <Palette className="h-4 w-4 text-amber-400" />
                  <span>Kho Filter Màu CapCut</span>
                </span>
              </button>
              {SHOW_API_DOCS && (
                <button
                  type="button"
                  onClick={() => setSection({ kind: "api_docs" })}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    section?.kind === "api_docs"
                      ? "bg-sky-600/20 text-sky-200"
                      : "text-zinc-300 hover:bg-zinc-800/70"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <Code2 className="h-4 w-4 text-sky-400" />
                    <span>API &amp; Hướng dẫn</span>
                  </span>
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Right Main Content */}
        <div>
          {section?.kind === "auto_option2" ? (
            <AutoPipelineRunner
              hasFullFeatures={hasFullFeatures}
              onOpenContentTab={onOpenContentTab}
              onOpenPresetEditor={() => setSection({ kind: "studio_editor" })}
              onOpenSiteIssues={onOpenIssuesTab}
              onOpenSettingsTab={onOpenSettingsTab}
              onOpenLicenseTab={onOpenLicenseTab}
            />
          ) : section?.kind === "batch_option1" && hasFullFeatures ? (
            <BatchPresetRunner
              onOpenContentTab={onOpenContentTab}
              onOpenPresetEditor={() => setSection({ kind: "studio_editor" })}
              onOpenSettingsTab={onOpenSettingsTab}
            />
          ) : section?.kind === "studio_editor" ? (
            <VideoStudioEditorView />
          ) : section?.kind === "capcut_filters" ? (
            <CapcutFilterGallery />
          ) : section?.kind === "api_docs" ? (
            <MediaApiDocsView />
          ) : section?.kind === "story_scraper" ? (
            <StoryScraperView
              onOpenIssuesTab={onOpenIssuesTab}
              onOpenLicenseTab={onOpenLicenseTab}
            />
          ) : section?.kind === "reels_downloader" ? (
            <ReelsDownloaderView onOpenFolderList={handleOpenFolderFromDownloader} />
          ) : section?.kind === "dir_path" ? (
            <VideoListBrowser dirPath={section.dirPath} />
          ) : activeFolder ? (
            <VideoListBrowser
              folderId={activeFolder.id}
              title={activeFolder.name}
              headerActions={
                activeFolder.slug === "reels_download" ? (
                  <button
                    type="button"
                    onClick={() => void handlePickReelsDir()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
                  >
                    <FolderCog className="h-3.5 w-3.5" />
                    Đổi thư mục lưu
                  </button>
                ) : undefined
              }
            />
          ) : (
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-10 text-center text-xs text-zinc-400">
              <Film className="mx-auto h-7 w-7 text-zinc-600" />
              <div className="mt-2">Đang tải thư viện Media...</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
