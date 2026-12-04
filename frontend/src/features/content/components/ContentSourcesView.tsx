import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Check,
  Copy,
  ExternalLink,
  Film,
  FolderPlus,
  Loader2,
  Pencil,
  Play,
  Plus,
  Search,
  Trash2,
  Video,
  X,
} from "lucide-react";
import { formatDuration, formatFileSize, type VideoFileItem } from "../../../shared/components/media";
import {
  attachVideosToSource,
  createContentSource,
  deleteContentSource,
  fetchContentSources,
  openUrlInAppBrowser,
  updateContentSource,
} from "../api";
import {
  contentItemToVideoFile,
  contentSourceSampleToVideoFile,
  type ContentSource,
  type ContentSourceStatus,
} from "../types";

interface ContentSourcesViewProps {
  backendBaseUrl: string;
  onPreviewVideo: (videos: VideoFileItem[], index: number) => void;
  onNotify: (tone: "ok" | "error", text: string) => void;
  onDataChanged: () => void;
}

const SOURCE_STATUS_META: Record<ContentSourceStatus, { label: string; badge: string }> = {
  waiting_video: {
    label: "Chờ gắn Video",
    badge: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  },
  ready: {
    label: "Đã có Video · Sẵn sàng",
    badge: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  },
  used: {
    label: "Đã đăng hết",
    badge: "border-sky-500/40 bg-sky-500/15 text-sky-300",
  },
  archived: {
    label: "Lưu trữ",
    badge: "border-zinc-700 bg-zinc-800/80 text-zinc-400",
  },
};

export function ContentSourcesView({
  backendBaseUrl,
  onPreviewVideo,
  onNotify,
  onDataChanged,
}: ContentSourcesViewProps) {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<ContentSourceStatus | "all">("all");
  const [search, setSearch] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const handleCopyVideoPath = async (videoPath: string, key: string, label: string) => {
    if (!videoPath) return;
    await navigator.clipboard.writeText(videoPath);
    setCopiedKey(key);
    onNotify("ok", `Đã copy ${label} vào clipboard.`);
    window.setTimeout(() => setCopiedKey(null), 1500);
  };

  // Attach Videos modal (supports both Electron multi-file picker & manual path lines)
  const [attachingSource, setAttachingSource] = useState<ContentSource | null>(null);
  const [manualPathsText, setManualPathsText] = useState("");
  const [attachPresetLabel, setAttachPresetLabel] = useState("");

  // Create / Edit Source modal
  const [sourceModalMode, setSourceModalMode] = useState<"create" | "edit" | null>(null);
  const [editingSource, setEditingSource] = useState<ContentSource | null>(null);
  const [titleDraft, setTitleDraft] = useState("");
  const [captionDraft, setCaptionDraft] = useState("");
  const [linkDraft, setLinkDraft] = useState("");
  const [samplePathDraft, setSamplePathDraft] = useState("");

  const sourcesQuery = useQuery({
    queryKey: ["content-sources", statusFilter, search],
    queryFn: () => fetchContentSources({ status: statusFilter, search }),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["content-sources"] });
    void queryClient.invalidateQueries({ queryKey: ["content-items"] });
    onDataChanged();
  };

  const attachMutation = useMutation({
    mutationFn: ({
      sourceId,
      paths,
      presetName,
    }: {
      sourceId: number;
      paths: string[];
      presetName?: string;
    }) => attachVideosToSource(sourceId, paths, presetName || null),
    onSuccess: (res) => {
      setAttachingSource(null);
      setManualPathsText("");
      setAttachPresetLabel("");
      onNotify("ok", res.message);
      invalidate();
    },
    onError: (err: Error) => onNotify("error", err.message),
  });

  const saveSourceMutation = useMutation({
    mutationFn: async () => {
      if (sourceModalMode === "edit" && editingSource) {
        return updateContentSource(editingSource.id, {
          title: titleDraft.trim(),
          caption: captionDraft,
          first_chapter_url: linkDraft.trim(),
          sample_video_path: samplePathDraft.trim() || null,
          sync_children_caption: true,
        });
      }
      return createContentSource({
        title: titleDraft.trim() || "Nguồn thủ công",
        caption: captionDraft,
        first_chapter_url: linkDraft.trim(),
        sample_video_path: samplePathDraft.trim() || null,
        origin_mode: "manual",
        status: "waiting_video",
      });
    },
    onSuccess: (saved) => {
      setSourceModalMode(null);
      setEditingSource(null);
      onNotify("ok", `Đã lưu Gói Nguồn '${saved.title}'.`);
      invalidate();
    },
    onError: (err: Error) => onNotify("error", err.message),
  });

  const deleteMutation = useMutation({
    mutationFn: (sourceId: number) =>
      deleteContentSource(sourceId, { deleteChildren: false, deleteSampleFile: false }),
    onSuccess: () => {
      onNotify("ok", "Đã xóa Gói Nguồn (giữ nguyên các video con đã gắn).");
      invalidate();
    },
    onError: (err: Error) => onNotify("error", err.message),
  });

  const handleQuickPickAttach = async (src: ContentSource) => {
    if (window.desktopApi?.selectVideoFiles) {
      const picked = await window.desktopApi.selectVideoFiles();
      if (picked && picked.length > 0) {
        attachMutation.mutate({ sourceId: src.id, paths: picked });
      }
      return;
    }
    setAttachingSource(src);
    setManualPathsText("");
    setAttachPresetLabel("");
  };

  const openEditSource = (src: ContentSource) => {
    setEditingSource(src);
    setTitleDraft(src.title);
    setCaptionDraft(src.caption);
    setLinkDraft(src.first_chapter_url);
    setSamplePathDraft(src.sample_video_path ?? "");
    setSourceModalMode("edit");
  };

  const openCreateSource = () => {
    setEditingSource(null);
    setTitleDraft("");
    setCaptionDraft("");
    setLinkDraft("");
    setSamplePathDraft("");
    setSourceModalMode("create");
  };

  const summary = sourcesQuery.data?.summary ?? {
    total: 0,
    waiting_video_count: 0,
    ready_count: 0,
    used_count: 0,
    archived_count: 0,
  };
  const sources = sourcesQuery.data?.sources ?? [];

  return (
    <div className="space-y-4">
      {/* Filter & Actions Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              ["all", `Tất cả (${summary.total})`],
              ["waiting_video", `Chờ gắn Video (${summary.waiting_video_count})`],
              ["ready", `Đã có Video (${summary.ready_count})`],
              ["used", `Đã đăng hết (${summary.used_count})`],
            ] as [ContentSourceStatus | "all", string][]
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => setStatusFilter(k)}
              className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                statusFilter === k
                  ? k === "waiting_video"
                    ? "bg-amber-600 text-white"
                    : "bg-indigo-600 text-white"
                  : "border border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-white"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[200px]">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tìm tên truyện, caption, link..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <button
            type="button"
            onClick={openCreateSource}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <Plus className="h-3.5 w-3.5" />
            Tạo Nguồn thủ công
          </button>
        </div>
      </div>

      {/* Sources List */}
      {sourcesQuery.isLoading ? (
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-10 text-center text-xs text-zinc-400">
          <Loader2 className="mx-auto mb-2 h-5 w-5 animate-spin text-indigo-400" />
          Đang tải danh sách Gói Nguồn Content...
        </div>
      ) : sources.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-10 text-center">
          <Video className="mx-auto h-9 w-9 text-zinc-600" />
          <h3 className="mt-3 text-sm font-semibold text-white">Chưa có Gói Nguồn Content nào</h3>
          <p className="mt-1 text-xs text-zinc-400">
            Chạy <strong>Media Studio → Tự động Reels (Kiểu 1 hoặc Kiểu 2)</strong> hoặc tạo Nguồn thủ công để quản lý 1 truyện ↔ nhiều video + Video mẫu đối chiếu.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {sources.map((src) => {
            const st = SOURCE_STATUS_META[src.status] ?? SOURCE_STATUS_META.waiting_video;
            const sampleVf = contentSourceSampleToVideoFile(src);
            const sampleThumb = src.sample_thumbnail_url
              ? `${backendBaseUrl}${src.sample_thumbnail_url}`
              : null;

            return (
              <div
                key={src.id}
                className="flex flex-col gap-4 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4 md:flex-row"
              >
                {/* Reference Sample Video Card */}
                <div className="w-full shrink-0 md:w-36">
                  <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-amber-300/90">
                    Video mẫu đối chiếu
                  </div>
                  <button
                    type="button"
                    disabled={!sampleVf}
                    onClick={() => {
                      if (sampleVf) onPreviewVideo([sampleVf], 0);
                    }}
                    className="group relative block aspect-[9/14] w-full overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950 text-left disabled:cursor-default"
                  >
                    {sampleThumb && src.sample_video_exists ? (
                      <img
                        src={sampleThumb}
                        alt={src.title}
                        loading="lazy"
                        className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
                      />
                    ) : (
                      <div className="flex h-full w-full flex-col items-center justify-center gap-1 p-2 text-center text-[10px] text-zinc-500">
                        <Film className="h-6 w-6 text-zinc-700" />
                        <span>Chưa có video mẫu</span>
                      </div>
                    )}
                    {sampleVf && (
                      <>
                        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/80 via-transparent to-black/20" />
                        <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition group-hover:opacity-100">
                          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-amber-500/90 text-black shadow-lg">
                            <Play className="ml-0.5 h-4 w-4 fill-current" />
                          </div>
                        </div>
                        <div className="pointer-events-none absolute inset-x-1.5 bottom-1.5 flex items-center justify-between text-[9px] font-medium text-zinc-200">
                          <span className="rounded bg-black/75 px-1 py-0.5">
                            {formatDuration(src.sample_video_duration_seconds)}
                          </span>
                          <span className="rounded bg-black/75 px-1 py-0.5">
                            {formatFileSize(src.sample_video_size_bytes)}
                          </span>
                        </div>
                      </>
                    )}
                  </button>
                  {src.sample_video_path && (
                    <button
                      type="button"
                      onClick={() =>
                        void handleCopyVideoPath(
                          src.sample_video_path!,
                          `sample-${src.id}`,
                          "đường dẫn video mẫu",
                        )
                      }
                      title={`Sao chép đường dẫn video mẫu: ${src.sample_video_path}`}
                      className="mt-1.5 inline-flex w-full items-center justify-center gap-1 rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[10px] text-zinc-300 hover:bg-zinc-800 hover:text-white"
                    >
                      {copiedKey === `sample-${src.id}` ? (
                        <Check className="h-3 w-3 text-emerald-400" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                      {copiedKey === `sample-${src.id}` ? "Đã copy" : "Copy đường dẫn"}
                    </button>
                  )}
                </div>

                {/* Source Info & Attached Child Videos */}
                <div className="flex min-w-0 flex-1 flex-col justify-between space-y-3">
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${st.badge}`}>
                            {st.label}
                          </span>
                          <span className="rounded-full border border-zinc-700 bg-zinc-950 px-2 py-0.5 text-[10px] text-zinc-300">
                            {src.video_count} video đã gắn ({src.ready_video_count} sẵn sàng · {src.used_video_count} đã đăng)
                          </span>
                          {src.total_chapters !== null && (
                            <span className="inline-flex items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 px-2 py-0.5 text-[10px] text-violet-300">
                              <BookOpen className="h-2.5 w-2.5" />
                              {src.total_chapters} chương
                            </span>
                          )}
                        </div>
                        <h3 className="truncate text-sm font-semibold text-white">{src.title}</h3>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          disabled={attachMutation.isPending}
                          onClick={() => void handleQuickPickAttach(src)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          <FolderPlus className="h-3.5 w-3.5" />
                          + Thêm Video
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setAttachingSource(src);
                            setManualPathsText("");
                            setAttachPresetLabel("");
                          }}
                          title="Nhập đường dẫn file video thủ công"
                          className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-800"
                        >
                          Dán đường dẫn
                        </button>
                        <button
                          type="button"
                          onClick={() => openEditSource(src)}
                          title="Sửa tiêu đề / Caption / Link Ch1"
                          className="rounded-lg border border-zinc-700 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (window.confirm(`Xóa Gói Nguồn '${src.title}'? (Các video con vẫn được giữ lại)`)) {
                              deleteMutation.mutate(src.id);
                            }
                          }}
                          title="Xóa Gói Nguồn"
                          className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {src.caption && (
                      <div className="line-clamp-3 whitespace-pre-wrap rounded-xl border border-zinc-800/80 bg-zinc-950/70 p-2.5 text-xs text-zinc-300">
                        {src.caption}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                      {src.first_chapter_url && (
                        <button
                          type="button"
                          onClick={() =>
                            void openUrlInAppBrowser(src.first_chapter_url, `Chương 1 · ${src.title}`)
                          }
                          className="inline-flex items-center gap-1 text-emerald-300 hover:underline"
                        >
                          <ExternalLink className="h-3 w-3" />
                          Link Chương 1
                        </button>
                      )}
                      {src.source_reels_url && (
                        <button
                          type="button"
                          onClick={() =>
                            void openUrlInAppBrowser(src.source_reels_url!, `Reels gốc · ${src.title}`)
                          }
                          className="inline-flex items-center gap-1 text-sky-300 hover:underline"
                        >
                          <ExternalLink className="h-3 w-3" />
                          Link Reels gốc
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Child Videos strip */}
                  <div className="border-t border-zinc-800/80 pt-2.5">
                    {src.items.length === 0 ? (
                      <div className="text-[11px] text-amber-300/90">
                        Chưa gắn video nào — bấm <strong>+ Thêm Video</strong> để chọn 1 hoặc nhiều file video (mỗi video sẽ đăng tối đa 1 Page).
                      </div>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {src.items.map((item) => {
                          const vf = contentItemToVideoFile(item);
                          return (
                            <div
                              key={item.id}
                              className="inline-flex items-center rounded-lg border border-zinc-800 bg-zinc-950 text-[11px] text-zinc-200 transition hover:border-indigo-500/50"
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  if (vf) onPreviewVideo([vf], 0);
                                }}
                                className="inline-flex items-center gap-2 px-2.5 py-1.5 text-left"
                              >
                                <Play className="h-3 w-3 text-indigo-400" />
                                <span className="max-w-[180px] truncate font-medium">
                                  {item.preset_name ? `[${item.preset_name}] ` : ""}
                                  {item.video_filename || item.title}
                                </span>
                                {item.owner_page_name ? (
                                  <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] text-sky-300">
                                    Page: {item.owner_page_name} ({item.posted_count}x)
                                  </span>
                                ) : (
                                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                                    Chưa gán Page
                                  </span>
                                )}
                              </button>
                              {item.video_path && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    void handleCopyVideoPath(
                                      item.video_path,
                                      `child-${item.id}`,
                                      "đường dẫn video",
                                    )
                                  }
                                  title={`Sao chép đường dẫn video: ${item.video_path}`}
                                  className="border-l border-zinc-800 px-2 py-1.5 text-zinc-400 hover:bg-zinc-800/80 hover:text-white"
                                >
                                  {copiedKey === `child-${item.id}` ? (
                                    <Check className="h-3 w-3 text-emerald-400" />
                                  ) : (
                                    <Copy className="h-3 w-3" />
                                  )}
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Modal: Attach Videos by Path or Picker */}
      {attachingSource && (
        <div
          onClick={() => setAttachingSource(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <div>
                <h4 className="text-sm font-semibold text-white">Gắn thêm Video vào Nguồn</h4>
                <p className="text-xs text-zinc-400">{attachingSource.title}</p>
              </div>
              <button
                type="button"
                onClick={() => setAttachingSource(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-3">
              {window.desktopApi?.selectVideoFiles && (
                <button
                  type="button"
                  onClick={async () => {
                    const picked = await window.desktopApi!.selectVideoFiles();
                    if (picked.length > 0) {
                      setManualPathsText((prev) =>
                        [prev.trim(), ...picked].filter(Boolean).join("\n"),
                      );
                    }
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25"
                >
                  <FolderPlus className="h-3.5 w-3.5" />
                  Chọn nhiều file video từ máy tính
                </button>
              )}

              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Danh sách đường dẫn file video (mỗi dòng 1 file)
                </label>
                <textarea
                  rows={5}
                  value={manualPathsText}
                  onChange={(e) => setManualPathsText(e.target.value)}
                  placeholder={"C:\\Videos\\ban_1.mp4\nC:\\Videos\\ban_2.mp4"}
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Nhãn biến thể / Preset (tuỳ chọn)
                </label>
                <input
                  type="text"
                  value={attachPresetLabel}
                  onChange={(e) => setAttachPresetLabel(e.target.value)}
                  placeholder="VD: CapCut ngoài / Tự edit"
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-emerald-500 focus:outline-none"
                />
              </div>

              <div className="flex items-center justify-end gap-2 border-t border-zinc-800 pt-3">
                <button
                  type="button"
                  onClick={() => setAttachingSource(null)}
                  className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Huỷ
                </button>
                <button
                  type="button"
                  disabled={attachMutation.isPending}
                  onClick={() => {
                    const paths = manualPathsText
                      .split(/\r?\n/)
                      .map((s) => s.trim().replace(/^["']|["']$/g, ""))
                      .filter(Boolean);
                    if (paths.length === 0) {
                      onNotify("error", "Hãy chọn hoặc dán ít nhất 1 đường dẫn file video.");
                      return;
                    }
                    attachMutation.mutate({
                      sourceId: attachingSource.id,
                      paths,
                      presetName: attachPresetLabel.trim() || undefined,
                    });
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  {attachMutation.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Gắn Video vào Nguồn
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Create / Edit Source */}
      {sourceModalMode && (
        <div
          onClick={() => setSourceModalMode(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <h4 className="text-sm font-semibold text-white">
                {sourceModalMode === "edit" ? "Sửa Gói Nguồn Content" : "Tạo Gói Nguồn Content"}
              </h4>
              <button
                type="button"
                onClick={() => setSourceModalMode(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                saveSourceMutation.mutate();
              }}
              className="mt-4 space-y-3"
            >
              <div>
                <label className="block text-xs font-medium text-zinc-300">Tiêu đề truyện / nguồn</label>
                <input
                  type="text"
                  value={titleDraft}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-300">Caption (đã kèm link cuối bài)</label>
                <textarea
                  rows={4}
                  value={captionDraft}
                  onChange={(e) => setCaptionDraft(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-300">Link Chương 1 (dùng cho First Comment)</label>
                <input
                  type="text"
                  value={linkDraft}
                  onChange={(e) => setLinkDraft(e.target.value)}
                  placeholder="https://..."
                  className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-zinc-300">
                  Video mẫu đối chiếu (tuỳ chọn)
                </label>
                <div className="mt-1 flex items-center gap-2">
                  <input
                    type="text"
                    value={samplePathDraft}
                    onChange={(e) => setSamplePathDraft(e.target.value)}
                    placeholder="Đường dẫn file video mẫu..."
                    className="flex-1 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-xs text-white focus:border-indigo-500 focus:outline-none"
                  />
                  {window.desktopApi?.selectVideoFiles && (
                    <button
                      type="button"
                      onClick={async () => {
                        const picked = await window.desktopApi!.selectVideoFiles();
                        if (picked[0]) setSamplePathDraft(picked[0]);
                      }}
                      className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
                    >
                      Chọn file
                    </button>
                  )}
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 border-t border-zinc-800 pt-3">
                <button
                  type="button"
                  onClick={() => setSourceModalMode(null)}
                  className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  Huỷ
                </button>
                <button
                  type="submit"
                  disabled={saveSourceMutation.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {saveSourceMutation.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Lưu Nguồn
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
