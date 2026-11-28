import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  Copy,
  Download,
  Film,
  Image as ImageIcon,
  Layers,
  Palette,
  Play,
  Plus,
  RefreshCw,
  Save,
  Sliders,
  Sparkles,
  Subtitles,
  Trash2,
  Type,
  Upload,
} from "lucide-react";
import { getBackendBaseUrl } from "../../../../shared/api/client";
import { VideoPreviewModal, fetchVideos } from "../../../../shared/components/media";
import type { VideoFileItem } from "../../../../shared/components/media";
import {
  createStudioPreset,
  deleteStudioIcon,
  deleteStudioOutro,
  deleteStudioPreset,
  duplicateStudioPreset,
  fetchColorFilters,
  fetchStudioIcons,
  fetchStudioOutros,
  fetchStudioPresets,
  fetchStudioSettings,
  fetchTestRenderJobStatus,
  installRealesrganTool,
  startPresetTestRenderJob,
  updateStudioPreset,
  uploadStudioIcon,
  uploadStudioOutro,
} from "./api";
import type {
  BackgroundMode,
  CanvasOverlayItem,
  EnhanceMode,
  PresetTestRenderResult,
  StudioPresetItem,
  StudioPresetPayload,
  SubtitleConfig,
  TestRenderJobStatus,
  WhisperModel,
} from "./types";

type EditorPanelTab = "filter" | "transform" | "enhance" | "subtitle" | "overlays";

type CanvasDragState =
  | { mode: "move-overlay"; id: string }
  | { mode: "move-subtitle" }
  | {
      mode: "resize-text-width";
      id: string;
      side: "left" | "right";
      startClientX: number;
      startWidthPct: number;
    }
  | {
      mode: "resize-text-scale";
      id: string;
      centerX: number;
      centerY: number;
      startDist: number;
      startFontSize: number;
      startWidthPct: number;
      wasFixedWidth: boolean;
    }
  | {
      mode: "resize-icon-corner";
      id: string;
      centerX: number;
      centerY: number;
      startDist: number;
      startWidthPct: number;
      startHeightPct: number | null;
    }
  | {
      mode: "resize-icon-x";
      id: string;
      side: "left" | "right";
      startClientX: number;
      startWidthPct: number;
      lockedHeightPct: number;
    }
  | {
      mode: "resize-icon-y";
      id: string;
      side: "top" | "bottom";
      startClientY: number;
      startHeightPct: number;
    };

const DEFAULT_SUBTITLE_CFG: SubtitleConfig = {
  pos_y_percent: 76,
  font_size: 54,
  font_name: "Arial",
  text_color: "#FFFFFF",
  highlight_color: "#FACC15",
  outline_color: "#000000",
  outline_width: 3,
  bg_color: "#000000",
  bg_opacity: 0.45,
  highlight_active_word: true,
  max_words_per_line: 4,
};

function makeEmptyDraft(defaultName = "Preset mới"): StudioPresetPayload {
  return {
    name: defaultName,
    description: "",
    filter_id: null,
    filter_intensity: 100,
    outro_id: null,
    zoom_percent: 100,
    offset_y_percent: 0,
    background_mode: "blur",
    speed: 1.0,
    enhance_mode: "none",
    enhance_strength: 55,
    subtitle_enabled: false,
    subtitle_model: "small.en",
    subtitle_config: { ...DEFAULT_SUBTITLE_CFG },
    overlays: [],
  };
}

function presetToDraft(p: StudioPresetItem): StudioPresetPayload {
  return {
    name: p.name,
    description: p.description ?? "",
    filter_id: p.filter_id,
    filter_intensity: p.filter_intensity,
    outro_id: p.outro_id,
    zoom_percent: p.zoom_percent,
    offset_y_percent: p.offset_y_percent,
    background_mode: p.background_mode,
    speed: p.speed,
    enhance_mode: p.enhance_mode,
    enhance_strength: p.enhance_strength,
    subtitle_enabled: p.subtitle_enabled,
    subtitle_model: p.subtitle_model,
    subtitle_config: { ...DEFAULT_SUBTITLE_CFG, ...p.subtitle_config },
    overlays: p.overlays.map((o) => ({ ...o })),
  };
}

function hexWithOpacity(hex: string | null | undefined, opacity: number): string {
  const s = (hex || "#000000").replace("#", "");
  const full = s.length === 3 ? s.split("").map((c) => c + c).join("") : s.padEnd(6, "0");
  const r = parseInt(full.slice(0, 2), 16) || 0;
  const g = parseInt(full.slice(2, 4), 16) || 0;
  const b = parseInt(full.slice(4, 6), 16) || 0;
  return `rgba(${r}, ${g}, ${b}, ${Math.max(0, Math.min(1, opacity))})`;
}

export function VideoStudioEditorView() {
  const queryClient = useQueryClient();
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const presetNameInputRef = useRef<HTMLInputElement | null>(null);
  const hasInitializedPresetRef = useRef(false);

  const [backendUrl, setBackendUrl] = useState("http://127.0.0.1:8765");
  const [activeTab, setActiveTab] = useState<EditorPanelTab>("filter");
  const [editingPresetId, setEditingPresetId] = useState<number | null>(null);
  const [draft, setDraft] = useState<StudioPresetPayload>(() => makeEmptyDraft());
  const [selectedOverlayId, setSelectedOverlayId] = useState<string | null>(null);
  const [sampleVideoPath, setSampleVideoPath] = useState<string>("");
  const [debouncedIntensity, setDebouncedIntensity] = useState<number>(100);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [previewVideoModal, setPreviewVideoModal] = useState<VideoFileItem | null>(null);
  const [lastTestRender, setLastTestRender] = useState<PresetTestRenderResult | null>(null);
  const [renderJob, setRenderJob] = useState<TestRenderJobStatus | null>(null);

  // Drag & resize state on interactive Canvas
  const [dragState, setDragState] = useState<CanvasDragState | null>(null);

  // Icon upload state
  const [iconName, setIconName] = useState("");
  const [iconFile, setIconFile] = useState<File | null>(null);
  const [iconRemoveBg, setIconRemoveBg] = useState(true);

  // Outro upload state
  const [outroName, setOutroName] = useState("");
  const [outroFile, setOutroFile] = useState<File | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then((url) => setBackendUrl(url.replace(/\/+$/, "")));
  }, []);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedIntensity(draft.filter_intensity), 140);
    return () => clearTimeout(t);
  }, [draft.filter_intensity]);

  const settingsQuery = useQuery({
    queryKey: ["studio-settings"],
    queryFn: fetchStudioSettings,
  });

  const filtersQuery = useQuery({
    queryKey: ["studio-filters"],
    queryFn: () => fetchColorFilters(),
  });

  const presetsQuery = useQuery({
    queryKey: ["studio-presets"],
    queryFn: fetchStudioPresets,
  });

  const iconsQuery = useQuery({
    queryKey: ["studio-icons"],
    queryFn: fetchStudioIcons,
  });

  const outrosQuery = useQuery({
    queryKey: ["studio-outros"],
    queryFn: fetchStudioOutros,
  });

  const videosQuery = useQuery({
    queryKey: ["media-videos", "reels_download_studio_sample"],
    queryFn: () => fetchVideos({ folderSlug: "reels_download", sortBy: "newest" }),
  });

  const filters = filtersQuery.data ?? [];
  const presets = presetsQuery.data ?? [];
  const icons = iconsQuery.data ?? [];
  const outros = outrosQuery.data ?? [];
  const sampleVideos = videosQuery.data?.videos ?? [];
  const st = settingsQuery.data;

  // Auto-select first sample video if available
  useEffect(() => {
    if (!sampleVideoPath && sampleVideos.length > 0) {
      setSampleVideoPath(sampleVideos[0].path);
    }
  }, [sampleVideoPath, sampleVideos]);

  // Auto-load first saved preset ONCE on initial mount (never override when user clicks "+ Mới")
  useEffect(() => {
    if (!hasInitializedPresetRef.current && presetsQuery.isSuccess) {
      hasInitializedPresetRef.current = true;
      if (presets.length > 0) {
        setEditingPresetId(presets[0].id);
        setDraft(presetToDraft(presets[0]));
      }
    }
  }, [presetsQuery.isSuccess, presets]);

  const savePresetMutation = useMutation({
    mutationFn: async () => {
      if (editingPresetId !== null) {
        return updateStudioPreset(editingPresetId, {
          ...draft,
          clear_filter: draft.filter_id === null,
          clear_outro: draft.outro_id === null,
        });
      }
      return createStudioPreset(draft);
    },
    onSuccess: (saved) => {
      setEditingPresetId(saved.id);
      setDraft(presetToDraft(saved));
      setBanner({ tone: "ok", text: `Đã lưu Preset '${saved.name}' thành công.` });
      void queryClient.invalidateQueries({ queryKey: ["studio-presets"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const duplicateMutation = useMutation({
    mutationFn: duplicateStudioPreset,
    onSuccess: (copy) => {
      setEditingPresetId(copy.id);
      setDraft(presetToDraft(copy));
      setBanner({ tone: "ok", text: `Đã nhân bản thành '${copy.name}'.` });
      void queryClient.invalidateQueries({ queryKey: ["studio-presets"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deletePresetMutation = useMutation({
    mutationFn: deleteStudioPreset,
    onSuccess: (_d, deletedId) => {
      if (editingPresetId === deletedId) {
        setEditingPresetId(null);
        setDraft(makeEmptyDraft());
      }
      setBanner({ tone: "ok", text: "Đã xóa Preset." });
      void queryClient.invalidateQueries({ queryKey: ["studio-presets"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const uploadIconMutation = useMutation({
    mutationFn: uploadStudioIcon,
    onSuccess: (created) => {
      setIconName("");
      setIconFile(null);
      setBanner({
        tone: "ok",
        text: `Đã thêm Icon '${created.name}'${created.has_removed_bg ? " (đã tách nền)" : ""}.`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-icons"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteIconMutation = useMutation({
    mutationFn: deleteStudioIcon,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["studio-icons"] });
    },
  });

  const uploadOutroMutation = useMutation({
    mutationFn: uploadStudioOutro,
    onSuccess: (created) => {
      setOutroName("");
      setOutroFile(null);
      setDraft((prev) => ({ ...prev, outro_id: created.id }));
      setBanner({
        tone: "ok",
        text: `Đã tải lên Video Outro '${created.name}' và gắn vào Preset hiện tại.`,
      });
      void queryClient.invalidateQueries({ queryKey: ["studio-outros"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteOutroMutation = useMutation({
    mutationFn: deleteStudioOutro,
    onSuccess: (_d, deletedId) => {
      setDraft((prev) => (prev.outro_id === deletedId ? { ...prev, outro_id: null } : prev));
      void queryClient.invalidateQueries({ queryKey: ["studio-outros"] });
    },
  });

  const installEsrganMutation = useMutation({
    mutationFn: installRealesrganTool,
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      void queryClient.invalidateQueries({ queryKey: ["studio-settings"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const testRenderMutation = useMutation({
    mutationFn: async () => {
      if (!sampleVideoPath) {
        throw new Error("Hãy chọn 1 video mẫu từ reels_download trước khi render thử.");
      }
      const saved =
        editingPresetId !== null
          ? await updateStudioPreset(editingPresetId, {
              ...draft,
              clear_filter: draft.filter_id === null,
              clear_outro: draft.outro_id === null,
            })
          : await createStudioPreset(draft);
      setEditingPresetId(saved.id);
      void queryClient.invalidateQueries({ queryKey: ["studio-presets"] });
      return startPresetTestRenderJob(saved.id, sampleVideoPath);
    },
    onSuccess: (job) => {
      setBanner(null);
      setRenderJob(job);
    },
    onError: (err: Error) => {
      setRenderJob(null);
      setBanner({ tone: "error", text: err.message });
    },
  });

  // Poll active test-render job every 400ms for real-time percentage progress
  useEffect(() => {
    if (!renderJob || renderJob.status !== "running") return;
    let active = true;
    const timer = setInterval(() => {
      void fetchTestRenderJobStatus(renderJob.job_id)
        .then((next) => {
          if (!active) return;
          setRenderJob(next);
          if (next.status === "done" && next.result) {
            const res = next.result;
            setLastTestRender(res);
            setBanner({ tone: "ok", text: res.message });
            void queryClient.invalidateQueries({ queryKey: ["studio-presets"] });
            setPreviewVideoModal({
              name: res.filename,
              stem: res.filename.replace(/\.[^.]+$/, ""),
              extension: ".mp4",
              path: res.output_path,
              size_bytes: res.size_bytes,
              duration_seconds: res.duration_seconds,
              width: res.width,
              height: res.height,
              aspect_ratio: res.width && res.height ? `${res.width}:${res.height}` : "9:16",
              fps: null,
              codec: res.encoder_used,
              modified_at: new Date().toISOString(),
              thumbnail_url: res.thumbnail_url,
              stream_url: res.stream_url,
            });
          } else if (next.status === "failed") {
            setBanner({
              tone: "error",
              text: next.error_message || "Render thử thất bại.",
            });
          }
        })
        .catch(() => {
          // transient poll error ignored; next tick retries
        });
    }, 400);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [renderJob]);

  const isRendering = testRenderMutation.isPending || renderJob?.status === "running";

  // Preview frame URL with live LUT color applied
  const framePreviewUrl = useMemo(() => {
    const q = new URLSearchParams();
    if (draft.filter_id !== null && debouncedIntensity > 0) {
      q.set("filter_id", String(draft.filter_id));
      q.set("intensity", String(debouncedIntensity));
    } else {
      q.set("intensity", "0");
    }
    if (sampleVideoPath) {
      q.set("video_path", sampleVideoPath);
    }
    return `${backendUrl}/api/v1/studio/filters/preview-frame?${q.toString()}`;
  }, [backendUrl, draft.filter_id, debouncedIntensity, sampleVideoPath]);

  const iconById = useMemo(() => {
    const m = new Map<number, (typeof icons)[number]>();
    for (const ico of icons) m.set(ico.id, ico);
    return m;
  }, [icons]);

  const selectedOverlay =
    draft.overlays.find((o) => o.id === selectedOverlayId) ?? null;

  const updateOverlay = (id: string, patch: Partial<CanvasOverlayItem>) => {
    setDraft((prev) => ({
      ...prev,
      overlays: prev.overlays.map((o) => (o.id === id ? { ...o, ...patch } : o)),
    }));
  };

  const addTextOverlay = () => {
    const newItem: CanvasOverlayItem = {
      id: `txt_${Date.now()}`,
      kind: "text",
      x_percent: 50,
      y_percent: 18,
      opacity: 1,
      z_index: draft.overlays.length + 1,
      text: "PART 1 - WATCH TILL END",
      font_size: 46,
      font_name: "Arial",
      bold: true,
      text_color: "#FFFFFF",
      bg_color: "#E11D48",
      bg_opacity: 0.85,
      border_radius: 14,
      padding_x: 24,
      padding_y: 12,
      stroke_color: "#000000",
      stroke_width: 2,
      max_width_percent: 78,
      fixed_width: false,
      width_percent: 40,
      height_percent: null,
    };
    setDraft((prev) => ({ ...prev, overlays: [...prev.overlays, newItem] }));
    setSelectedOverlayId(newItem.id);
    setActiveTab("overlays");
  };

  const addIconOverlay = (iconId: number) => {
    const newItem: CanvasOverlayItem = {
      id: `ico_${Date.now()}`,
      kind: "icon",
      x_percent: 82,
      y_percent: 14,
      opacity: 1,
      z_index: draft.overlays.length + 1,
      font_size: 40,
      font_name: "Arial",
      bold: true,
      text_color: "#FFFFFF",
      bg_color: null,
      bg_opacity: 0,
      border_radius: 0,
      padding_x: 0,
      padding_y: 0,
      stroke_color: null,
      stroke_width: 0,
      max_width_percent: 80,
      fixed_width: false,
      icon_id: iconId,
      width_percent: 24,
      height_percent: null,
    };
    setDraft((prev) => ({ ...prev, overlays: [...prev.overlays, newItem] }));
    setSelectedOverlayId(newItem.id);
    setActiveTab("overlays");
  };

  const removeOverlay = (id: string) => {
    setDraft((prev) => ({ ...prev, overlays: prev.overlays.filter((o) => o.id !== id) }));
    if (selectedOverlayId === id) setSelectedOverlayId(null);
  };

  // Window-level pointer move/up while dragging or resizing on Canvas so handles never drop
  useEffect(() => {
    if (!dragState) return;

    const onMove = (e: PointerEvent) => {
      if (!canvasRef.current) return;
      const rect = canvasRef.current.getBoundingClientRect();

      if (dragState.mode === "move-subtitle") {
        const yPct = Math.max(5, Math.min(95, ((e.clientY - rect.top) / rect.height) * 100));
        setDraft((prev) => ({
          ...prev,
          subtitle_config: {
            ...prev.subtitle_config,
            pos_y_percent: Math.round(yPct * 10) / 10,
          },
        }));
        return;
      }

      if (dragState.mode === "move-overlay") {
        const xPct = Math.max(4, Math.min(96, ((e.clientX - rect.left) / rect.width) * 100));
        const yPct = Math.max(4, Math.min(96, ((e.clientY - rect.top) / rect.height) * 100));
        updateOverlay(dragState.id, {
          x_percent: Math.round(xPct * 10) / 10,
          y_percent: Math.round(yPct * 10) / 10,
        });
        return;
      }

      if (dragState.mode === "resize-text-width") {
        const dxPx = e.clientX - dragState.startClientX;
        const signedDx = dragState.side === "right" ? dxPx : -dxPx;
        const deltaPct = (signedDx * 2 / rect.width) * 100;
        const nextW = Math.max(16, Math.min(96, Math.round((dragState.startWidthPct + deltaPct) * 10) / 10));
        updateOverlay(dragState.id, { max_width_percent: nextW, fixed_width: true });
        return;
      }

      if (dragState.mode === "resize-text-scale") {
        const curDist = Math.max(
          10,
          Math.hypot(e.clientX - dragState.centerX, e.clientY - dragState.centerY),
        );
        const ratio = curDist / Math.max(10, dragState.startDist);
        const nextFont = Math.max(16, Math.min(140, Math.round(dragState.startFontSize * ratio)));
        const patch: Partial<CanvasOverlayItem> = { font_size: nextFont };
        if (dragState.wasFixedWidth) {
          patch.max_width_percent = Math.max(
            16,
            Math.min(96, Math.round(dragState.startWidthPct * ratio * 10) / 10),
          );
        }
        updateOverlay(dragState.id, patch);
        return;
      }

      if (dragState.mode === "resize-icon-corner") {
        const curDist = Math.max(
          10,
          Math.hypot(e.clientX - dragState.centerX, e.clientY - dragState.centerY),
        );
        const ratio = curDist / Math.max(10, dragState.startDist);
        const nextW = Math.max(5, Math.min(94, Math.round(dragState.startWidthPct * ratio * 10) / 10));
        const nextH =
          dragState.startHeightPct != null
            ? Math.max(4, Math.min(94, Math.round(dragState.startHeightPct * ratio * 10) / 10))
            : null;
        updateOverlay(dragState.id, { width_percent: nextW, height_percent: nextH });
        return;
      }

      if (dragState.mode === "resize-icon-x") {
        const dxPx = e.clientX - dragState.startClientX;
        const signedDx = dragState.side === "right" ? dxPx : -dxPx;
        const deltaPct = (signedDx * 2 / rect.width) * 100;
        const nextW = Math.max(5, Math.min(94, Math.round((dragState.startWidthPct + deltaPct) * 10) / 10));
        updateOverlay(dragState.id, {
          width_percent: nextW,
          height_percent: dragState.lockedHeightPct,
        });
        return;
      }

      if (dragState.mode === "resize-icon-y") {
        const dyPx = e.clientY - dragState.startClientY;
        const signedDy = dragState.side === "bottom" ? dyPx : -dyPx;
        const deltaPct = (signedDy * 2 / rect.height) * 100;
        const nextH = Math.max(4, Math.min(94, Math.round((dragState.startHeightPct + deltaPct) * 10) / 10));
        updateOverlay(dragState.id, { height_percent: nextH });
      }
    };

    const onUp = () => setDragState(null);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [dragState]);

  const openPresetPreviewModal = (p: StudioPresetItem) => {
    if (!p.preview_video_path || !p.preview_stream_url || !p.preview_thumbnail_url) return;
    setPreviewVideoModal({
      name: `${p.name} (Preview).mp4`,
      stem: p.name,
      extension: ".mp4",
      path: p.preview_video_path,
      size_bytes: p.preview_size_bytes,
      duration_seconds: p.preview_duration_seconds,
      width: null,
      height: null,
      aspect_ratio: "9:16",
      fps: null,
      codec: null,
      modified_at: p.updated_at,
      thumbnail_url: p.preview_thumbnail_url,
      stream_url: p.preview_stream_url,
    });
  };

  const activePresetItem = presets.find((p) => p.id === editingPresetId) ?? null;

  // Scale factor from 1080p logical render space to ~315px canvas preview width
  const previewScale = 315 / 1080;

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Video Studio Canvas &amp; Quản Lý Preset
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Nạp video mẫu → kéo thả Text, Icon, Phụ đề, chỉnh Filter CapCut, Zoom, Tốc độ, Dịch dọc, Làm nét → Lưu thành nhiều Preset để chạy hàng loạt.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          {st?.nvenc_available && (
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-1 font-medium text-emerald-300">
              GPU NVENC sẵn sàng
            </span>
          )}
          {st?.whisper_available && (
            <span className="rounded-full bg-indigo-500/15 px-2.5 py-1 font-medium text-indigo-300">
              Whisper Offline OK
            </span>
          )}
          {st?.realesrgan_available && (
            <span className="rounded-full bg-amber-500/15 px-2.5 py-1 font-medium text-amber-300">
              AI Real-ESRGAN GPU OK
            </span>
          )}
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

      {/* 3-Column Studio Workspace */}
      <div className="grid gap-4 xl:grid-cols-[230px_1fr_340px]">
        {/* Column 1: Saved Presets + Sample Video Picker */}
        <div className="space-y-3">
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                Presets ({presets.length})
              </span>
              <button
                type="button"
                onClick={() => {
                  hasInitializedPresetRef.current = true;
                  setEditingPresetId(null);
                  setDraft(makeEmptyDraft(`Preset ${presets.length + 1}`));
                  setSelectedOverlayId(null);
                  setBanner({
                    tone: "ok",
                    text: "Đang tạo Preset mới — chỉnh thông số trên Canvas rồi bấm 'Lưu Preset'.",
                  });
                  setTimeout(() => {
                    presetNameInputRef.current?.focus();
                    presetNameInputRef.current?.select();
                  }, 30);
                }}
                className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-indigo-500"
              >
                <Plus className="h-3 w-3" />
                Mới
              </button>
            </div>

            <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
              {presets.length === 0 && (
                <div className="rounded-lg border border-dashed border-zinc-800 p-3 text-center text-[11px] text-zinc-500">
                  Chưa có Preset nào. Chỉnh Canvas bên cạnh rồi bấm <strong>Lưu Preset</strong>.
                </div>
              )}
              {presets.map((p) => {
                const active = editingPresetId === p.id;
                return (
                  <div
                    key={p.id}
                    className={`group rounded-lg border p-2 text-xs transition ${
                      active
                        ? "border-indigo-500 bg-indigo-500/15"
                        : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setEditingPresetId(p.id);
                        setDraft(presetToDraft(p));
                        setSelectedOverlayId(null);
                      }}
                      className="w-full text-left"
                    >
                      <div className="truncate font-medium text-white">{p.name}</div>
                      <div className="mt-1 flex flex-wrap gap-1 text-[9px] text-zinc-400">
                        {p.filter_name && (
                          <span className="rounded bg-amber-500/15 px-1 py-0.5 text-amber-300">
                            {p.filter_name}
                          </span>
                        )}
                        {p.zoom_percent > 100 && (
                          <span className="rounded bg-zinc-800 px-1 py-0.5">{p.zoom_percent}%</span>
                        )}
                        {p.speed !== 1 && (
                          <span className="rounded bg-zinc-800 px-1 py-0.5">{p.speed}x</span>
                        )}
                        {p.enhance_mode !== "none" && (
                          <span className="rounded bg-emerald-500/15 px-1 py-0.5 text-emerald-300">
                            {p.enhance_mode === "ai_realesrgan" ? "AI 2x" : "HD"}
                          </span>
                        )}
                        {p.subtitle_enabled && (
                          <span className="rounded bg-sky-500/15 px-1 py-0.5 text-sky-300">Sub EN</span>
                        )}
                        {p.outro_name && (
                          <span className="rounded bg-fuchsia-500/15 px-1 py-0.5 text-fuchsia-300">
                            + Outro
                          </span>
                        )}
                      </div>
                    </button>

                    <div className="mt-1.5 flex items-center justify-between gap-1">
                      <div>
                        {p.preview_stream_url && (
                          <button
                            type="button"
                            onClick={() => openPresetPreviewModal(p)}
                            title={`Xem video preview đã render của '${p.name}'`}
                            className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 hover:bg-emerald-500/25"
                          >
                            <Play className="h-2.5 w-2.5 fill-current" />
                            Preview
                          </button>
                        )}
                      </div>
                      <div className="flex items-center gap-1 opacity-75 group-hover:opacity-100">
                        <button
                          type="button"
                          onClick={() => duplicateMutation.mutate(p.id)}
                          title="Nhân bản Preset"
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                        >
                          <Copy className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (window.confirm(`Xóa Preset '${p.name}'?`)) {
                              deletePresetMutation.mutate(p.id);
                            }
                          }}
                          title="Xóa Preset"
                          className="rounded p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Sample Video Picker */}
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
            <label className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
              <Film className="h-3.5 w-3.5 text-indigo-400" />
              Video mẫu trên Canvas
            </label>
            <select
              value={sampleVideoPath}
              onChange={(e) => setSampleVideoPath(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
            >
              <option value="">Ảnh mẫu Studio mặc định</option>
              {sampleVideos.map((v) => (
                <option key={v.path} value={v.path}>
                  {v.name} ({v.width ?? "?"}×{v.height ?? "?"})
                </option>
              ))}
            </select>
            {activePresetItem?.preview_stream_url && activePresetItem.preview_thumbnail_url ? (
              <div className="mt-2.5 space-y-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-2">
                <div className="flex items-center gap-2">
                  <img
                    src={`${backendUrl}${activePresetItem.preview_thumbnail_url}`}
                    alt={activePresetItem.name}
                    className="h-12 w-8 shrink-0 rounded bg-black object-cover"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[11px] font-medium text-emerald-200">
                      Preview của Preset này
                    </div>
                    <div className="text-[10px] text-zinc-400">
                      {activePresetItem.preview_duration_seconds != null
                        ? `${activePresetItem.preview_duration_seconds.toFixed(1)}s`
                        : "Đã lưu"}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => openPresetPreviewModal(activePresetItem)}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-emerald-600/20 px-2.5 py-1.5 text-[11px] font-medium text-emerald-300 hover:bg-emerald-600/30"
                >
                  <Play className="h-3 w-3 fill-current" />
                  Xem Preview Preset
                </button>
              </div>
            ) : lastTestRender && editingPresetId === lastTestRender.preset_id ? (
              <button
                type="button"
                onClick={() =>
                  setPreviewVideoModal({
                    name: lastTestRender.filename,
                    stem: lastTestRender.filename.replace(/\.[^.]+$/, ""),
                    extension: ".mp4",
                    path: lastTestRender.output_path,
                    size_bytes: lastTestRender.size_bytes,
                    duration_seconds: lastTestRender.duration_seconds,
                    width: lastTestRender.width,
                    height: lastTestRender.height,
                    aspect_ratio: "9:16",
                    fps: null,
                    codec: lastTestRender.encoder_used,
                    modified_at: new Date().toISOString(),
                    thumbnail_url: lastTestRender.thumbnail_url,
                    stream_url: lastTestRender.stream_url,
                  })
                }
                className="mt-2 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20"
              >
                <Play className="h-3 w-3" />
                Xem Preview Preset
              </button>
            ) : null}
          </div>
        </div>

        {/* Column 2: Interactive 9:16 Canvas */}
        <div className="flex flex-col items-center space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
          {/* Preset Name + Save / Test Render Bar */}
          <div className="flex w-full flex-wrap items-center gap-2">
            <input
              ref={presetNameInputRef}
              type="text"
              value={draft.name}
              onChange={(e) => setDraft((p) => ({ ...p, name: e.target.value }))}
              placeholder="Tên Preset (VD: Reels Warm + Sub EN)"
              className="min-w-[180px] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs font-medium text-white focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => savePresetMutation.mutate()}
              disabled={savePresetMutation.isPending || !draft.name.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {savePresetMutation.isPending ? "Đang lưu..." : "Lưu Preset"}
            </button>
            <button
              type="button"
              onClick={() => testRenderMutation.mutate()}
              disabled={isRendering || !sampleVideoPath}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              title="Lưu Preset và render thử trực tiếp trên video mẫu để kiểm tra"
            >
              {isRendering ? (
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              {isRendering
                ? `Đang render ${Math.round(renderJob?.progress_percent ?? 0)}%`
                : "Render thử"}
            </button>
          </div>

          {/* Live Render Progress Bar */}
          {renderJob && (renderJob.status === "running" || renderJob.status === "done") && (
            <div className="w-full rounded-xl border border-emerald-500/30 bg-emerald-500/5 px-3 py-2">
              <div className="flex items-center justify-between text-[11px]">
                <span className="truncate font-medium text-emerald-200">
                  {renderJob.progress_message || "Đang xử lý video..."}
                </span>
                <span className="ml-2 font-mono font-bold text-emerald-300">
                  {Math.round(renderJob.progress_percent)}%
                </span>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-teal-400 transition-all duration-300"
                  style={{ width: `${Math.max(2, Math.min(100, renderJob.progress_percent))}%` }}
                />
              </div>
            </div>
          )}

          {/* 9:16 Interactive Canvas Stage */}
          <div
            ref={canvasRef}
            onClick={() => setSelectedOverlayId(null)}
            className="relative aspect-[9/16] w-[315px] select-none overflow-hidden rounded-2xl border-2 border-zinc-700 bg-black shadow-2xl"
          >
            {/* Background layer when offset_y or zoom reveals edges */}
            {draft.background_mode === "blur" && (
              <img
                src={framePreviewUrl}
                alt=""
                draggable={false}
                className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-80 blur-xl"
              />
            )}

            {/* Main Video Frame with Zoom + Offset Y */}
            <img
              key={framePreviewUrl}
              src={framePreviewUrl}
              alt="Canvas preview"
              draggable={false}
              style={{
                transform: `translateY(${draft.offset_y_percent}%) scale(${draft.zoom_percent / 100})`,
              }}
              className="pointer-events-none relative h-full w-full object-contain transition-transform duration-75"
            />

            {/* Draggable & Resizable Text & Icon Overlays */}
            {draft.overlays.map((ov) => {
              const selected = selectedOverlayId === ov.id;
              const ico = ov.kind === "icon" && ov.icon_id ? iconById.get(ov.icon_id) : null;

              const startTextWidthResize = (
                e: React.PointerEvent<HTMLDivElement>,
                side: "left" | "right",
              ) => {
                e.stopPropagation();
                if (!canvasRef.current) return;
                const canvasRect = canvasRef.current.getBoundingClientRect();
                const elRect = e.currentTarget.parentElement?.getBoundingClientRect();
                const currentW = ov.fixed_width
                  ? ov.max_width_percent
                  : elRect
                    ? Math.min(96, Math.max(16, (elRect.width / canvasRect.width) * 100))
                    : ov.max_width_percent;
                setDragState({
                  mode: "resize-text-width",
                  id: ov.id,
                  side,
                  startClientX: e.clientX,
                  startWidthPct: currentW,
                });
              };

              const startTextCornerScale = (e: React.PointerEvent<HTMLDivElement>) => {
                e.stopPropagation();
                const parentRect = e.currentTarget.parentElement?.getBoundingClientRect();
                if (!parentRect) return;
                const centerX = parentRect.left + parentRect.width / 2;
                const centerY = parentRect.top + parentRect.height / 2;
                const startDist = Math.max(10, Math.hypot(e.clientX - centerX, e.clientY - centerY));
                setDragState({
                  mode: "resize-text-scale",
                  id: ov.id,
                  centerX,
                  centerY,
                  startDist,
                  startFontSize: ov.font_size,
                  startWidthPct: ov.max_width_percent,
                  wasFixedWidth: Boolean(ov.fixed_width),
                });
              };

              const startIconCornerResize = (e: React.PointerEvent<HTMLDivElement>) => {
                e.stopPropagation();
                const parentRect = e.currentTarget.parentElement?.getBoundingClientRect();
                if (!parentRect) return;
                const centerX = parentRect.left + parentRect.width / 2;
                const centerY = parentRect.top + parentRect.height / 2;
                const startDist = Math.max(10, Math.hypot(e.clientX - centerX, e.clientY - centerY));
                setDragState({
                  mode: "resize-icon-corner",
                  id: ov.id,
                  centerX,
                  centerY,
                  startDist,
                  startWidthPct: ov.width_percent,
                  startHeightPct: ov.height_percent ?? null,
                });
              };

              const startIconSideX = (
                e: React.PointerEvent<HTMLDivElement>,
                side: "left" | "right",
              ) => {
                e.stopPropagation();
                if (!canvasRef.current) return;
                const canvasRect = canvasRef.current.getBoundingClientRect();
                const elRect = e.currentTarget.parentElement?.getBoundingClientRect();
                const lockedH =
                  ov.height_percent ??
                  (elRect
                    ? Math.max(4, Math.min(94, Math.round((elRect.height / canvasRect.height) * 1000) / 10))
                    : Math.round(ov.width_percent * (9 / 16) * 10) / 10);
                setDragState({
                  mode: "resize-icon-x",
                  id: ov.id,
                  side,
                  startClientX: e.clientX,
                  startWidthPct: ov.width_percent,
                  lockedHeightPct: lockedH,
                });
              };

              const startIconSideY = (
                e: React.PointerEvent<HTMLDivElement>,
                side: "top" | "bottom",
              ) => {
                e.stopPropagation();
                if (!canvasRef.current) return;
                const canvasRect = canvasRef.current.getBoundingClientRect();
                const elRect = e.currentTarget.parentElement?.getBoundingClientRect();
                const startH =
                  ov.height_percent ??
                  (elRect
                    ? Math.max(4, Math.min(94, Math.round((elRect.height / canvasRect.height) * 1000) / 10))
                    : Math.round(ov.width_percent * (9 / 16) * 10) / 10);
                setDragState({
                  mode: "resize-icon-y",
                  id: ov.id,
                  side,
                  startClientY: e.clientY,
                  startHeightPct: startH,
                });
              };

              return (
                <div
                  key={ov.id}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    setSelectedOverlayId(ov.id);
                    setActiveTab("overlays");
                    setDragState({ mode: "move-overlay", id: ov.id });
                  }}
                  onClick={(e) => e.stopPropagation()}
                  style={{
                    left: `${ov.x_percent}%`,
                    top: `${ov.y_percent}%`,
                    transform: "translate(-50%, -50%)",
                    opacity: ov.opacity,
                    zIndex: 10 + ov.z_index,
                    width:
                      ov.kind === "icon"
                        ? `${ov.width_percent}%`
                        : ov.fixed_width
                          ? `${ov.max_width_percent}%`
                          : undefined,
                    height:
                      ov.kind === "icon" && ov.height_percent != null
                        ? `${ov.height_percent}%`
                        : undefined,
                    maxWidth: ov.kind === "text" ? `${ov.max_width_percent}%` : undefined,
                  }}
                  className={`absolute cursor-move ${
                    selected
                      ? "ring-2 ring-indigo-400 ring-offset-1 ring-offset-black/40"
                      : "hover:ring-1 hover:ring-white/50"
                  }`}
                >
                  {ov.kind === "text" ? (
                    <div
                      style={{
                        fontFamily: ov.font_name,
                        fontSize: `${Math.max(10, Math.round(ov.font_size * previewScale))}px`,
                        fontWeight: ov.bold ? 700 : 400,
                        color: ov.text_color,
                        backgroundColor: ov.bg_color
                          ? hexWithOpacity(ov.bg_color, ov.bg_opacity)
                          : "transparent",
                        borderRadius: `${Math.round(ov.border_radius * previewScale)}px`,
                        padding: `${Math.round(ov.padding_y * previewScale)}px ${Math.round(
                          ov.padding_x * previewScale,
                        )}px`,
                        textShadow:
                          ov.stroke_width > 0 && ov.stroke_color
                            ? `0 0 ${Math.max(1, ov.stroke_width)}px ${ov.stroke_color}`
                            : undefined,
                        lineHeight: 1.2,
                      }}
                      className="w-full whitespace-pre-wrap break-words text-center"
                    >
                      {ov.text || "Text"}
                    </div>
                  ) : ico ? (
                    <img
                      src={`${backendUrl}${ico.image_url}`}
                      alt={ico.name}
                      draggable={false}
                      className={`h-full w-full ${ov.height_percent != null ? "object-fill" : "object-contain"}`}
                    />
                  ) : (
                    <div className="rounded bg-rose-600/80 px-2 py-1 text-[10px] text-white">
                      Icon #{ov.icon_id}
                    </div>
                  )}

                  {/* Interactive Resize Handles when selected */}
                  {selected && ov.kind === "text" && (
                    <>
                      {/* 4 Corner Handles -> Scale Font Size */}
                      <div
                        onPointerDown={startTextCornerScale}
                        title="Kéo góc để phóng to / thu nhỏ chữ"
                        className="absolute -left-1.5 -top-1.5 h-3 w-3 cursor-nwse-resize rounded-full border-2 border-indigo-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={startTextCornerScale}
                        title="Kéo góc để phóng to / thu nhỏ chữ"
                        className="absolute -right-1.5 -top-1.5 h-3 w-3 cursor-nesw-resize rounded-full border-2 border-indigo-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={startTextCornerScale}
                        title="Kéo góc để phóng to / thu nhỏ chữ"
                        className="absolute -bottom-1.5 -left-1.5 h-3 w-3 cursor-nesw-resize rounded-full border-2 border-indigo-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={startTextCornerScale}
                        title="Kéo góc để phóng to / thu nhỏ chữ"
                        className="absolute -bottom-1.5 -right-1.5 h-3 w-3 cursor-nwse-resize rounded-full border-2 border-indigo-500 bg-white shadow"
                      />
                      {/* Left / Right Side Handles -> Stretch / Shrink Box Width */}
                      <div
                        onPointerDown={(e) => startTextWidthResize(e, "left")}
                        title="Kéo cạnh trái để chỉnh dài / ngắn hộp chữ"
                        className="absolute -left-1.5 top-1/2 h-5 w-2 -translate-y-1/2 cursor-ew-resize rounded-full border border-indigo-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={(e) => startTextWidthResize(e, "right")}
                        title="Kéo cạnh phải để chỉnh dài / ngắn hộp chữ"
                        className="absolute -right-1.5 top-1/2 h-5 w-2 -translate-y-1/2 cursor-ew-resize rounded-full border border-indigo-500 bg-white shadow"
                      />
                    </>
                  )}

                  {selected && ov.kind === "icon" && (
                    <>
                      {/* 4 Corner Handles -> Proportional Scale */}
                      <div
                        onPointerDown={startIconCornerResize}
                        title="Kéo góc để phóng to / thu nhỏ đều"
                        className="absolute -left-1.5 -top-1.5 h-3 w-3 cursor-nwse-resize rounded-full border-2 border-amber-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={startIconCornerResize}
                        title="Kéo góc để phóng to / thu nhỏ đều"
                        className="absolute -right-1.5 -top-1.5 h-3 w-3 cursor-nesw-resize rounded-full border-2 border-amber-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={startIconCornerResize}
                        title="Kéo góc để phóng to / thu nhỏ đều"
                        className="absolute -bottom-1.5 -left-1.5 h-3 w-3 cursor-nesw-resize rounded-full border-2 border-amber-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={startIconCornerResize}
                        title="Kéo góc để phóng to / thu nhỏ đều"
                        className="absolute -bottom-1.5 -right-1.5 h-3 w-3 cursor-nwse-resize rounded-full border-2 border-amber-500 bg-white shadow"
                      />
                      {/* 4 Edge Handles -> Stretch Width / Height independently */}
                      <div
                        onPointerDown={(e) => startIconSideX(e, "left")}
                        title="Kéo cạnh trái để chỉnh độ rộng icon"
                        className="absolute -left-1.5 top-1/2 h-5 w-2 -translate-y-1/2 cursor-ew-resize rounded-full border border-amber-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={(e) => startIconSideX(e, "right")}
                        title="Kéo cạnh phải để chỉnh độ rộng icon"
                        className="absolute -right-1.5 top-1/2 h-5 w-2 -translate-y-1/2 cursor-ew-resize rounded-full border border-amber-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={(e) => startIconSideY(e, "top")}
                        title="Kéo cạnh trên để chỉnh chiều cao icon"
                        className="absolute -top-1.5 left-1/2 h-2 w-5 -translate-x-1/2 cursor-ns-resize rounded-full border border-amber-500 bg-white shadow"
                      />
                      <div
                        onPointerDown={(e) => startIconSideY(e, "bottom")}
                        title="Kéo cạnh dưới để chỉnh chiều cao icon"
                        className="absolute -bottom-1.5 left-1/2 h-2 w-5 -translate-x-1/2 cursor-ns-resize rounded-full border border-amber-500 bg-white shadow"
                      />
                    </>
                  )}
                </div>
              );
            })}

            {/* Draggable Auto Subtitle Preview Box */}
            {draft.subtitle_enabled && (
              <div
                onPointerDown={(e) => {
                  e.stopPropagation();
                  setActiveTab("subtitle");
                  setDragState({ mode: "move-subtitle" });
                }}
                onClick={(e) => e.stopPropagation()}
                style={{
                  left: "50%",
                  top: `${draft.subtitle_config.pos_y_percent}%`,
                  transform: "translate(-50%, -50%)",
                  zIndex: 40,
                }}
                className="absolute w-[88%] cursor-ns-resize rounded-lg border border-dashed border-sky-400/80 p-1 text-center"
                title="Kéo lên/xuống để chỉnh vị trí Phụ đề"
              >
                <span
                  style={{
                    fontFamily: draft.subtitle_config.font_name,
                    fontSize: `${Math.max(
                      11,
                      Math.round(draft.subtitle_config.font_size * previewScale),
                    )}px`,
                    fontWeight: 700,
                    color: draft.subtitle_config.text_color,
                    backgroundColor: hexWithOpacity(
                      draft.subtitle_config.bg_color,
                      draft.subtitle_config.bg_opacity,
                    ),
                    padding: "2px 8px",
                    borderRadius: "6px",
                    textShadow: `0 0 3px ${draft.subtitle_config.outline_color}`,
                  }}
                >
                  Auto{" "}
                  <span
                    style={{
                      color: draft.subtitle_config.highlight_active_word
                        ? draft.subtitle_config.highlight_color
                        : draft.subtitle_config.text_color,
                    }}
                  >
                    Subtitles
                  </span>{" "}
                  Here
                </span>
              </div>
            )}

            {/* Quick status badges at bottom-left */}
            <div className="pointer-events-none absolute bottom-2 left-2 flex flex-wrap gap-1 text-[9px]">
              <span className="rounded bg-black/75 px-1.5 py-0.5 text-zinc-200">
                Zoom {draft.zoom_percent}%
              </span>
              <span className="rounded bg-black/75 px-1.5 py-0.5 text-zinc-200">
                {draft.speed.toFixed(2)}x
              </span>
              {draft.offset_y_percent !== 0 && (
                <span className="rounded bg-black/75 px-1.5 py-0.5 text-zinc-200">
                  Y {draft.offset_y_percent > 0 ? `+${draft.offset_y_percent}` : draft.offset_y_percent}%
                </span>
              )}
              {draft.outro_id != null && (
                <span className="rounded bg-fuchsia-600/85 px-1.5 py-0.5 font-medium text-white">
                  + Outro
                </span>
              )}
            </div>
          </div>

          <p className="text-[11px] text-zinc-500">
            Nhấn vào <strong>Text</strong> hoặc <strong>Icon</strong> trên Canvas rồi kéo <strong>4 góc</strong> để chỉnh to/nhỏ, kéo <strong>cạnh bên</strong> để chỉnh dài/ngắn.
          </p>
        </div>

        {/* Column 3: 5-Tab Property Inspector */}
        <div className="flex flex-col rounded-xl border border-zinc-800 bg-zinc-900/50">
          {/* Inspector Tabs */}
          <div className="grid grid-cols-5 border-b border-zinc-800 p-1.5 text-[10px]">
            {(
              [
                { id: "filter", label: "Filter", icon: Palette },
                { id: "transform", label: "Video", icon: Sliders },
                { id: "enhance", label: "Làm nét", icon: Sparkles },
                { id: "subtitle", label: "Sub EN", icon: Subtitles },
                { id: "overlays", label: "Text/Icon", icon: Layers },
              ] as const
            ).map((t) => {
              const Icon = t.icon;
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`flex flex-col items-center gap-1 rounded-lg py-1.5 font-medium transition ${
                    active
                      ? "bg-indigo-600 text-white"
                      : "text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{t.label}</span>
                </button>
              );
            })}
          </div>

          {/* Inspector Body */}
          <div className="max-h-[560px] flex-1 space-y-4 overflow-y-auto p-4 text-xs">
            {/* TAB 1: COLOR FILTER */}
            {activeTab === "filter" && (
              <div className="space-y-3">
                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-zinc-300">Cường độ Filter</span>
                    <span className="font-mono text-amber-300">{draft.filter_intensity}%</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    step={5}
                    value={draft.filter_intensity}
                    disabled={draft.filter_id === null}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, filter_intensity: Number(e.target.value) }))
                    }
                    className="w-full accent-amber-500 disabled:opacity-40"
                  />
                </div>

                <div className="grid grid-cols-3 gap-2">
                  <button
                    type="button"
                    onClick={() => setDraft((p) => ({ ...p, filter_id: null }))}
                    className={`rounded-lg border p-1.5 text-center ${
                      draft.filter_id === null
                        ? "border-amber-500 bg-amber-500/15 text-white"
                        : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex aspect-square items-center justify-center rounded bg-zinc-900">
                      <Palette className="h-5 w-5 text-zinc-600" />
                    </div>
                    <div className="mt-1 truncate text-[10px]">Không filter</div>
                  </button>

                  {filters.map((flt) => {
                    const active = draft.filter_id === flt.id;
                    return (
                      <button
                        key={flt.id}
                        type="button"
                        onClick={() => setDraft((p) => ({ ...p, filter_id: flt.id }))}
                        className={`relative rounded-lg border p-1 text-left ${
                          active
                            ? "border-amber-500 bg-amber-500/15"
                            : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                        }`}
                      >
                        <div className="relative aspect-square overflow-hidden rounded bg-zinc-900">
                          {flt.cover_url && (
                            <img
                              src={`${backendUrl}${flt.cover_url}`}
                              alt={flt.name}
                              className="h-full w-full object-cover"
                            />
                          )}
                          {active && (
                            <span className="absolute right-1 top-1 flex h-4 w-4 items-center justify-center rounded-full bg-amber-500 text-black">
                              <Check className="h-2.5 w-2.5 stroke-[3]" />
                            </span>
                          )}
                        </div>
                        <div className="mt-1 truncate text-[10px] text-white" title={flt.name}>
                          {flt.name}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* TAB 2: ZOOM, SPEED, OFFSET Y */}
            {activeTab === "transform" && (
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <div className="flex justify-between">
                    <span className="text-zinc-300">Zoom video (%)</span>
                    <span className="font-mono text-indigo-300">{draft.zoom_percent}%</span>
                  </div>
                  <input
                    type="range"
                    min={100}
                    max={220}
                    step={2}
                    value={draft.zoom_percent}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, zoom_percent: Number(e.target.value) }))
                    }
                    className="w-full accent-indigo-500"
                  />
                </div>

                <div className="space-y-1.5">
                  <div className="flex justify-between">
                    <span className="text-zinc-300">Dịch video lên / xuống (Offset Y)</span>
                    <span className="font-mono text-indigo-300">
                      {draft.offset_y_percent > 0 ? `+${draft.offset_y_percent}` : draft.offset_y_percent}%
                    </span>
                  </div>
                  <input
                    type="range"
                    min={-40}
                    max={40}
                    step={1}
                    value={draft.offset_y_percent}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, offset_y_percent: Number(e.target.value) }))
                    }
                    className="w-full accent-indigo-500"
                  />
                  <div className="flex justify-between text-[10px] text-zinc-500">
                    <span>Dịch lên (-40%)</span>
                    <button
                      type="button"
                      onClick={() => setDraft((p) => ({ ...p, offset_y_percent: 0 }))}
                      className="text-indigo-400 hover:underline"
                    >
                      Về giữa (0%)
                    </button>
                    <span>Dịch xuống (+40%)</span>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label className="text-zinc-300">Nền khoảng trống khi dịch video</label>
                  <div className="grid grid-cols-2 gap-2">
                    {(
                      [
                        { id: "blur", label: "Nền mờ (Blur)" },
                        { id: "black", label: "Nền đen" },
                      ] as { id: BackgroundMode; label: string }[]
                    ).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setDraft((p) => ({ ...p, background_mode: m.id }))}
                        className={`rounded-lg border py-1.5 text-xs font-medium ${
                          draft.background_mode === m.id
                            ? "border-indigo-500 bg-indigo-500/20 text-white"
                            : "border-zinc-800 bg-zinc-950 text-zinc-400"
                        }`}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="space-y-1.5">
                  <div className="flex justify-between">
                    <span className="text-zinc-300">Tốc độ video (Speed)</span>
                    <span className="font-mono text-emerald-300">{draft.speed.toFixed(2)}x</span>
                  </div>
                  <input
                    type="range"
                    min={0.5}
                    max={2.0}
                    step={0.05}
                    value={draft.speed}
                    onChange={(e) => setDraft((p) => ({ ...p, speed: Number(e.target.value) }))}
                    className="w-full accent-emerald-500"
                  />
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {[0.75, 1.0, 1.1, 1.25, 1.5].map((sp) => (
                      <button
                        key={sp}
                        type="button"
                        onClick={() => setDraft((p) => ({ ...p, speed: sp }))}
                        className={`rounded px-2 py-0.5 text-[10px] ${
                          Math.abs(draft.speed - sp) < 0.01
                            ? "bg-emerald-600 text-white"
                            : "bg-zinc-800 text-zinc-400 hover:text-white"
                        }`}
                      >
                        {sp}x
                      </button>
                    ))}
                  </div>
                </div>

                {/* Video Outro Upload & Picker */}
                <div className="space-y-2.5 border-t border-zinc-800 pt-3">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-fuchsia-300">
                      Video Outro (ghép tự động vào cuối)
                    </span>
                    {draft.outro_id != null && (
                      <button
                        type="button"
                        onClick={() => setDraft((p) => ({ ...p, outro_id: null }))}
                        className="text-[10px] text-zinc-400 hover:text-rose-300"
                      >
                        Bỏ gắn Outro
                      </button>
                    )}
                  </div>

                  {/* Upload new Outro */}
                  <div className="space-y-2 rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
                    <input
                      type="file"
                      accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.mkv,.webm"
                      onChange={(e) => {
                        const f = e.target.files?.[0] ?? null;
                        setOutroFile(f);
                        if (f && !outroName.trim()) {
                          setOutroName(f.name.replace(/\.[^.]+$/, ""));
                        }
                      }}
                      className="block w-full text-[11px] text-zinc-300 file:mr-2 file:rounded file:border-0 file:bg-zinc-800 file:px-2.5 file:py-1 file:text-[11px] file:text-white"
                    />
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={outroName}
                        onChange={(e) => setOutroName(e.target.value)}
                        placeholder="Tên đoạn Outro..."
                        className="flex-1 rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-white"
                      />
                      <button
                        type="button"
                        disabled={!outroFile || uploadOutroMutation.isPending}
                        onClick={() => {
                          if (!outroFile) return;
                          uploadOutroMutation.mutate({
                            name: outroName.trim() || outroFile.name.replace(/\.[^.]+$/, ""),
                            file: outroFile,
                          });
                        }}
                        className="inline-flex items-center gap-1 rounded bg-fuchsia-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-fuchsia-500 disabled:opacity-50"
                      >
                        <Upload className="h-3 w-3" />
                        {uploadOutroMutation.isPending ? "Đang tải..." : "Tải Outro"}
                      </button>
                    </div>
                  </div>

                  {/* Saved Outros List */}
                  <div className="space-y-1.5">
                    <button
                      type="button"
                      onClick={() => setDraft((p) => ({ ...p, outro_id: null }))}
                      className={`w-full rounded-lg border px-2.5 py-1.5 text-left text-[11px] ${
                        draft.outro_id == null
                          ? "border-fuchsia-500 bg-fuchsia-500/15 text-white"
                          : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:border-zinc-700"
                      }`}
                    >
                      Không ghép Outro
                    </button>

                    {outros.map((ou) => {
                      const picked = draft.outro_id === ou.id;
                      return (
                        <div
                          key={ou.id}
                          className={`flex items-center gap-2 rounded-lg border p-1.5 transition ${
                            picked
                              ? "border-fuchsia-500 bg-fuchsia-500/15"
                              : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => setDraft((p) => ({ ...p, outro_id: ou.id }))}
                            className="flex min-w-0 flex-1 items-center gap-2 text-left"
                          >
                            <img
                              src={`${backendUrl}${ou.thumbnail_url}`}
                              alt={ou.name}
                              className="h-10 w-8 shrink-0 rounded bg-black object-cover"
                            />
                            <div className="min-w-0 flex-1">
                              <div className="truncate text-[11px] font-medium text-white">
                                {ou.name}
                              </div>
                              <div className="text-[10px] text-zinc-500">
                                {ou.duration_seconds != null ? `${ou.duration_seconds.toFixed(1)}s` : "?"} ·{" "}
                                {ou.width ?? "?"}×{ou.height ?? "?"}
                              </div>
                            </div>
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setPreviewVideoModal({
                                name: ou.name,
                                stem: ou.name,
                                extension: ".mp4",
                                path: ou.file_path,
                                size_bytes: ou.size_bytes,
                                duration_seconds: ou.duration_seconds,
                                width: ou.width,
                                height: ou.height,
                                aspect_ratio: "9:16",
                                fps: null,
                                codec: null,
                                modified_at: ou.created_at,
                                thumbnail_url: ou.thumbnail_url,
                                stream_url: ou.stream_url,
                              })
                            }
                            title="Xem thử đoạn Outro"
                            className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                          >
                            <Play className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (window.confirm(`Xóa video Outro '${ou.name}'?`)) {
                                deleteOutroMutation.mutate(ou.id);
                              }
                            }}
                            title="Xóa Outro"
                            className="rounded p-1 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}

            {/* TAB 3: ENHANCE / UPSCALE */}
            {activeTab === "enhance" && (
              <div className="space-y-3">
                <div className="space-y-2">
                  {(
                    [
                      {
                        id: "none",
                        title: "Tắt làm nét",
                        desc: "Giữ nguyên độ nét video gốc (render nhanh nhất).",
                      },
                      {
                        id: "hd_fast",
                        title: "HD Nhanh — FFmpeg CAS (Khuyên dùng)",
                        desc: "Khử nhiễu nén + scale Lanczos 1080p + AMD FidelityFX CAS giống CapCut HD (~3–5s/video).",
                      },
                      {
                        id: "ai_realesrgan",
                        title: "AI Upscale 2x — Real-ESRGAN (GPU GTX 1650)",
                        desc: "Tái tạo chi tiết sâu qua Vulkan GPU cho video mờ (chậm hơn, ~20–60s/video).",
                      },
                    ] as { id: EnhanceMode; title: string; desc: string }[]
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setDraft((p) => ({ ...p, enhance_mode: opt.id }))}
                      className={`w-full rounded-xl border p-3 text-left transition ${
                        draft.enhance_mode === opt.id
                          ? "border-emerald-500 bg-emerald-500/10"
                          : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                      }`}
                    >
                      <div className="font-medium text-white">{opt.title}</div>
                      <div className="mt-0.5 text-[11px] text-zinc-400">{opt.desc}</div>
                    </button>
                  ))}
                </div>

                {draft.enhance_mode === "hd_fast" && (
                  <div className="space-y-1.5 pt-1">
                    <div className="flex justify-between">
                      <span className="text-zinc-300">Cường độ làm nét HD</span>
                      <span className="font-mono text-emerald-300">{draft.enhance_strength}%</span>
                    </div>
                    <input
                      type="range"
                      min={10}
                      max={100}
                      step={5}
                      value={draft.enhance_strength}
                      onChange={(e) =>
                        setDraft((p) => ({ ...p, enhance_strength: Number(e.target.value) }))
                      }
                      className="w-full accent-emerald-500"
                    />
                  </div>
                )}

                {draft.enhance_mode === "ai_realesrgan" && (
                  <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3 text-[11px]">
                    {st?.realesrgan_available ? (
                      <div className="text-emerald-300">
                        Đã sẵn sàng Real-ESRGAN GPU tại:{" "}
                        <span className="block truncate font-mono text-[10px] text-zinc-400">
                          {st.realesrgan_bin_path}
                        </span>
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <p className="text-amber-200">
                          Chưa có file <code>realesrgan-ncnn-vulkan.exe</code> (~40MB portable GPU Vulkan). Bấm nút bên dưới để tải và cài tự động 1 lần duy nhất:
                        </p>
                        <button
                          type="button"
                          onClick={() => installEsrganMutation.mutate()}
                          disabled={installEsrganMutation.isPending}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                        >
                          <Download className="h-3.5 w-3.5" />
                          {installEsrganMutation.isPending
                            ? "Đang tải từ GitHub..."
                            : "Tải & Cài AI Real-ESRGAN (GPU)"}
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* TAB 4: OFFLINE ENGLISH SUBTITLES */}
            {activeTab === "subtitle" && (
              <div className="space-y-3">
                <label className="flex cursor-pointer items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950 p-3">
                  <div>
                    <div className="font-medium text-white">Tự động tạo Phụ đề (Offline EN)</div>
                    <div className="text-[10px] text-zinc-400">
                      Nhận diện đoạn có thoại bằng faster-whisper + Silero VAD
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    checked={draft.subtitle_enabled}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, subtitle_enabled: e.target.checked }))
                    }
                    className="h-4 w-4 accent-sky-500"
                  />
                </label>

                {draft.subtitle_enabled && (
                  <div className="space-y-3">
                    <div>
                      <label className="text-zinc-300">Model nhận diện giọng nói</label>
                      <select
                        value={draft.subtitle_model}
                        onChange={(e) =>
                          setDraft((p) => ({
                            ...p,
                            subtitle_model: e.target.value as WhisperModel,
                          }))
                        }
                        className="mt-1 w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-white"
                      >
                        <option value="small.en">small.en (Chuẩn tiếng Anh cao — khuyên dùng)</option>
                        <option value="base.en">base.en (Nhanh hơn, nhẹ hơn)</option>
                      </select>
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-zinc-300">Vị trí dọc (Y%)</span>
                        <span className="font-mono text-sky-300">
                          {draft.subtitle_config.pos_y_percent}%
                        </span>
                      </div>
                      <input
                        type="range"
                        min={10}
                        max={92}
                        step={1}
                        value={draft.subtitle_config.pos_y_percent}
                        onChange={(e) =>
                          setDraft((p) => ({
                            ...p,
                            subtitle_config: {
                              ...p.subtitle_config,
                              pos_y_percent: Number(e.target.value),
                            },
                          }))
                        }
                        className="w-full accent-sky-500"
                      />
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-zinc-300">Cỡ chữ Phụ đề</span>
                        <span className="font-mono text-sky-300">
                          {draft.subtitle_config.font_size}px
                        </span>
                      </div>
                      <input
                        type="range"
                        min={24}
                        max={100}
                        step={2}
                        value={draft.subtitle_config.font_size}
                        onChange={(e) =>
                          setDraft((p) => ({
                            ...p,
                            subtitle_config: {
                              ...p.subtitle_config,
                              font_size: Number(e.target.value),
                            },
                          }))
                        }
                        className="w-full accent-sky-500"
                      />
                    </div>

                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="text-[10px] text-zinc-400">Màu chữ</label>
                        <input
                          type="color"
                          value={draft.subtitle_config.text_color}
                          onChange={(e) =>
                            setDraft((p) => ({
                              ...p,
                              subtitle_config: { ...p.subtitle_config, text_color: e.target.value },
                            }))
                          }
                          className="mt-1 h-8 w-full cursor-pointer rounded border border-zinc-700 bg-zinc-950"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-400">Highlight từ</label>
                        <input
                          type="color"
                          value={draft.subtitle_config.highlight_color}
                          onChange={(e) =>
                            setDraft((p) => ({
                              ...p,
                              subtitle_config: {
                                ...p.subtitle_config,
                                highlight_color: e.target.value,
                              },
                            }))
                          }
                          className="mt-1 h-8 w-full cursor-pointer rounded border border-zinc-700 bg-zinc-950"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] text-zinc-400">Màu nền</label>
                        <input
                          type="color"
                          value={draft.subtitle_config.bg_color}
                          onChange={(e) =>
                            setDraft((p) => ({
                              ...p,
                              subtitle_config: { ...p.subtitle_config, bg_color: e.target.value },
                            }))
                          }
                          className="mt-1 h-8 w-full cursor-pointer rounded border border-zinc-700 bg-zinc-950"
                        />
                      </div>
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between">
                        <span className="text-zinc-300">Độ đậm nền Sub</span>
                        <span className="font-mono text-sky-300">
                          {Math.round(draft.subtitle_config.bg_opacity * 100)}%
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.05}
                        value={draft.subtitle_config.bg_opacity}
                        onChange={(e) =>
                          setDraft((p) => ({
                            ...p,
                            subtitle_config: {
                              ...p.subtitle_config,
                              bg_opacity: Number(e.target.value),
                            },
                          }))
                        }
                        className="w-full accent-sky-500"
                      />
                    </div>

                    <label className="flex cursor-pointer items-center gap-2 text-zinc-300">
                      <input
                        type="checkbox"
                        checked={draft.subtitle_config.highlight_active_word}
                        onChange={(e) =>
                          setDraft((p) => ({
                            ...p,
                            subtitle_config: {
                              ...p.subtitle_config,
                              highlight_active_word: e.target.checked,
                            },
                          }))
                        }
                      />
                      <span>Đổi màu highlight từng từ đang đọc (kiểu CapCut)</span>
                    </label>
                  </div>
                )}
              </div>
            )}

            {/* TAB 5: TEXT & ICON OVERLAYS */}
            {activeTab === "overlays" && (
              <div className="space-y-4">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={addTextOverlay}
                    className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white hover:bg-indigo-500"
                  >
                    <Type className="h-3.5 w-3.5" />
                    + Thêm lớp Text
                  </button>
                </div>

                {/* Selected Layer Editor */}
                {selectedOverlay && (
                  <div className="space-y-2.5 rounded-xl border border-indigo-500/40 bg-indigo-500/5 p-3">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-indigo-300">
                        Đang chọn: {selectedOverlay.kind === "text" ? "Lớp Text" : "Lớp Icon"}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeOverlay(selectedOverlay.id)}
                        className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-2 py-0.5 text-[10px] text-rose-300 hover:bg-rose-500/30"
                      >
                        <Trash2 className="h-3 w-3" />
                        Xóa lớp
                      </button>
                    </div>

                    {selectedOverlay.kind === "text" ? (
                      <>
                        <textarea
                          rows={2}
                          value={selectedOverlay.text ?? ""}
                          onChange={(e) =>
                            updateOverlay(selectedOverlay.id, { text: e.target.value })
                          }
                          className="w-full rounded-lg border border-zinc-700 bg-zinc-950 p-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                        />

                        <div className="space-y-1">
                          <div className="flex justify-between text-[11px]">
                            <span className="text-zinc-400">Cỡ chữ (kéo 4 góc trên Canvas)</span>
                            <span className="font-mono text-white">{selectedOverlay.font_size}px</span>
                          </div>
                          <input
                            type="range"
                            min={16}
                            max={140}
                            step={2}
                            value={selectedOverlay.font_size}
                            onChange={(e) =>
                              updateOverlay(selectedOverlay.id, {
                                font_size: Number(e.target.value),
                              })
                            }
                            className="w-full accent-indigo-500"
                          />
                        </div>

                        <div className="space-y-1">
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-zinc-400">Độ dài hộp chữ (kéo cạnh trái/phải)</span>
                            <span className="font-mono text-white">
                              {Math.round(selectedOverlay.max_width_percent)}%
                            </span>
                          </div>
                          <input
                            type="range"
                            min={16}
                            max={96}
                            step={1}
                            value={selectedOverlay.max_width_percent}
                            onChange={(e) =>
                              updateOverlay(selectedOverlay.id, {
                                max_width_percent: Number(e.target.value),
                                fixed_width: true,
                              })
                            }
                            className="w-full accent-indigo-500"
                          />
                          <label className="flex cursor-pointer items-center gap-1.5 text-[10px] text-zinc-400">
                            <input
                              type="checkbox"
                              checked={Boolean(selectedOverlay.fixed_width)}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, { fixed_width: e.target.checked })
                              }
                            />
                            <span>Cố định độ dài nền hộp chữ theo khung kéo</span>
                          </label>
                        </div>

                        <div className="grid grid-cols-3 gap-2">
                          <div>
                            <label className="text-[10px] text-zinc-400">Màu chữ</label>
                            <input
                              type="color"
                              value={selectedOverlay.text_color}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, { text_color: e.target.value })
                              }
                              className="mt-1 h-7 w-full cursor-pointer rounded border border-zinc-700 bg-zinc-950"
                            />
                          </div>
                          <div>
                            <label className="text-[10px] text-zinc-400">Nền chữ</label>
                            <input
                              type="color"
                              value={selectedOverlay.bg_color ?? "#000000"}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, { bg_color: e.target.value })
                              }
                              className="mt-1 h-7 w-full cursor-pointer rounded border border-zinc-700 bg-zinc-950"
                            />
                          </div>
                          <div>
                            <label className="text-[10px] text-zinc-400">Độ đậm nền</label>
                            <input
                              type="range"
                              min={0}
                              max={1}
                              step={0.05}
                              value={selectedOverlay.bg_opacity}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  bg_opacity: Number(e.target.value),
                                })
                              }
                              className="mt-2.5 w-full accent-indigo-500"
                            />
                          </div>
                        </div>
                      </>
                    ) : (
                      <div className="space-y-2.5">
                        <div className="space-y-1">
                          <div className="flex justify-between text-[11px]">
                            <span className="text-zinc-400">Chiều rộng Icon (% khung)</span>
                            <span className="font-mono text-white">
                              {Math.round(selectedOverlay.width_percent)}%
                            </span>
                          </div>
                          <input
                            type="range"
                            min={5}
                            max={94}
                            step={1}
                            value={selectedOverlay.width_percent}
                            onChange={(e) =>
                              updateOverlay(selectedOverlay.id, {
                                width_percent: Number(e.target.value),
                              })
                            }
                            className="w-full accent-amber-500"
                          />
                        </div>

                        <div className="space-y-1">
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-zinc-400">Chiều cao Icon (% khung)</span>
                            <span className="font-mono text-white">
                              {selectedOverlay.height_percent != null
                                ? `${Math.round(selectedOverlay.height_percent)}%`
                                : "Tự động (tỷ lệ gốc)"}
                            </span>
                          </div>
                          <input
                            type="range"
                            min={4}
                            max={94}
                            step={1}
                            value={selectedOverlay.height_percent ?? Math.round(selectedOverlay.width_percent * 0.6)}
                            onChange={(e) =>
                              updateOverlay(selectedOverlay.id, {
                                height_percent: Number(e.target.value),
                              })
                            }
                            className="w-full accent-amber-500"
                          />
                          {selectedOverlay.height_percent != null && (
                            <button
                              type="button"
                              onClick={() =>
                                updateOverlay(selectedOverlay.id, { height_percent: null })
                              }
                              className="text-[10px] text-amber-400 hover:underline"
                            >
                              Khôi phục đúng tỷ lệ ảnh gốc
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Upload & Icon Library */}
                <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950 p-3">
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-zinc-300">
                    <ImageIcon className="h-3.5 w-3.5 text-amber-400" />
                    Kho Icon (PNG / Tự tách nền Offline)
                  </div>

                  <div className="space-y-2">
                    <input
                      type="file"
                      accept="image/*"
                      onChange={(e) => {
                        const f = e.target.files?.[0] ?? null;
                        setIconFile(f);
                        if (f && !iconName.trim()) {
                          setIconName(f.name.replace(/\.[^.]+$/, ""));
                        }
                      }}
                      className="block w-full text-[11px] text-zinc-300 file:mr-2 file:rounded file:border-0 file:bg-zinc-800 file:px-2.5 file:py-1 file:text-[11px] file:text-white"
                    />
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={iconName}
                        onChange={(e) => setIconName(e.target.value)}
                        placeholder="Tên icon..."
                        className="flex-1 rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-white"
                      />
                      <button
                        type="button"
                        disabled={!iconFile || uploadIconMutation.isPending}
                        onClick={() => {
                          if (!iconFile) return;
                          uploadIconMutation.mutate({
                            name: iconName.trim() || "Icon",
                            file: iconFile,
                            removeBg: iconRemoveBg,
                          });
                        }}
                        className="inline-flex items-center gap-1 rounded bg-amber-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                      >
                        <Upload className="h-3 w-3" />
                        {uploadIconMutation.isPending ? "Đang xử lý..." : "Tải lên"}
                      </button>
                    </div>
                    <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-400">
                      <input
                        type="checkbox"
                        checked={iconRemoveBg}
                        onChange={(e) => setIconRemoveBg(e.target.checked)}
                      />
                      <span>Tự tách nền tự động (AI rembg offline)</span>
                    </label>
                  </div>

                  {icons.length > 0 && (
                    <div className="grid grid-cols-4 gap-2 pt-2">
                      {icons.map((ico) => (
                        <div
                          key={ico.id}
                          className="group relative rounded-lg border border-zinc-800 bg-zinc-900 p-1.5"
                        >
                          <button
                            type="button"
                            onClick={() => addIconOverlay(ico.id)}
                            title={`Nhấn để thêm '${ico.name}' vào Canvas`}
                            className="flex aspect-square w-full items-center justify-center"
                          >
                            <img
                              src={`${backendUrl}${ico.image_url}`}
                              alt={ico.name}
                              className="max-h-full max-w-full object-contain"
                            />
                          </button>
                          <button
                            type="button"
                            onClick={() => deleteIconMutation.mutate(ico.id)}
                            title="Xóa icon"
                            className="absolute right-0.5 top-0.5 rounded bg-black/75 p-0.5 text-zinc-400 opacity-0 hover:text-rose-400 group-hover:opacity-100"
                          >
                            <Trash2 className="h-2.5 w-2.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Rendered Test Video Preview Modal */}
      {previewVideoModal && (
        <VideoPreviewModal
          videos={[previewVideoModal]}
          currentIndex={0}
          backendBaseUrl={backendUrl}
          onChangeIndex={() => {}}
          onClose={() => setPreviewVideoModal(null)}
        />
      )}
    </div>
  );
}
