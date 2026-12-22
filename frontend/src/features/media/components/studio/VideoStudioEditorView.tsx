import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  Bold,
  Check,
  Clock,
  Copy,
  Download,
  Film,
  FlipHorizontal2,
  FolderOpen,
  Image as ImageIcon,
  Italic,
  Layers,
  LayoutTemplate,
  Palette,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Scissors,
  ShieldCheck,
  Sliders,
  Sparkles,
  Subtitles,
  Trash2,
  Type,
  Upload,
  Volume2,
} from "lucide-react";
import { fetchLicenseStatus } from "../../../license/api";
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
  importStudioOutroFromPath,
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
  ImageFitMode,
  MotionZoomMode,
  OutputResolution,
  OverlayImageSource,
  PresetTestRenderResult,
  StudioPresetItem,
  StudioPresetPayload,
  SubtitleConfig,
  TargetFps,
  TestRenderJobStatus,
  VideoEditExportConfig,
  WhisperModel,
} from "./types";

type EditorPanelTab = "filter" | "transform" | "audio" | "subtitle" | "overlays" | "export";

const VIDEO_LAYER_ID = "__video__";

const FONT_OPTIONS = [
  { value: "Arial Black", label: "Arial Black (Siêu đậm — Reels)" },
  { value: "Impact", label: "Impact (Cao đậm — Meme/CTA)" },
  { value: "Arial", label: "Arial (Cơ bản)" },
  { value: "Segoe UI", label: "Segoe UI (Hiện đại)" },
  { value: "Trebuchet MS", label: "Trebuchet MS" },
  { value: "Verdana", label: "Verdana (Rộng dễ đọc)" },
  { value: "Tahoma", label: "Tahoma" },
  { value: "Georgia", label: "Georgia (Serif)" },
];

type CanvasDragState =
  | {
      mode: "move-video";
      startClientX: number;
      startClientY: number;
      startOffsetX: number;
      startOffsetY: number;
    }
  | {
      mode: "resize-video-corner";
      centerX: number;
      centerY: number;
      startDist: number;
      startZoom: number;
    }
  | {
      mode: "move-overlay";
      id: string;
      startClientX: number;
      startClientY: number;
      startX: number;
      startY: number;
    }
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

const DEFAULT_EXPORT_CFG: VideoEditExportConfig = {
  target_fps: "auto",
  output_resolution: "source",
  quality_cq_crf: 20,
  strip_metadata: true,
  horizontal_flip: false,
  brightness: 0,
  contrast: 1,
  saturation: 1,
  vignette_strength: 0,
  motion_zoom_mode: "none",
  motion_zoom_percent: 5,
  trim_start_seconds: 0,
  trim_end_seconds: 0,
  fade_in_seconds: 0,
  fade_out_seconds: 0,
  audio_volume_percent: 100,
  audio_normalize_loudness: false,
  audio_voice_clarity: false,
};

function makeEmptyDraft(defaultName = "Preset mới"): StudioPresetPayload {
  return {
    name: defaultName,
    description: "",
    filter_id: null,
    filter_intensity: 100,
    outro_id: null,
    zoom_percent: 100,
    offset_x_percent: 0,
    offset_y_percent: 0,
    background_mode: "blur",
    speed: 1.0,
    enhance_mode: "none",
    enhance_strength: 55,
    subtitle_enabled: false,
    subtitle_model: "small.en",
    subtitle_config: { ...DEFAULT_SUBTITLE_CFG },
    overlays: [],
    export_config: { ...DEFAULT_EXPORT_CFG },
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
    offset_x_percent: p.offset_x_percent ?? 0,
    offset_y_percent: p.offset_y_percent,
    background_mode: p.background_mode,
    speed: p.speed,
    enhance_mode: p.enhance_mode,
    enhance_strength: p.enhance_strength,
    subtitle_enabled: p.subtitle_enabled,
    subtitle_model: p.subtitle_model,
    subtitle_config: { ...DEFAULT_SUBTITLE_CFG, ...p.subtitle_config },
    overlays: p.overlays.map((o) => ({ ...o })),
    export_config: { ...DEFAULT_EXPORT_CFG, ...(p.export_config ?? {}) },
  };
}

function buildTextOutlineShadow(
  strokeColor: string | null | undefined,
  strokePx: number,
  shadowEnabled?: boolean,
): string | undefined {
  const parts: string[] = [];
  if (strokeColor && strokePx > 0.3) {
    const r = Math.min(10, strokePx);
    const steps = 12;
    for (let i = 0; i < steps; i++) {
      const angle = (i * 2 * Math.PI) / steps;
      const dx = (Math.cos(angle) * r).toFixed(1);
      const dy = (Math.sin(angle) * r).toFixed(1);
      parts.push(`${dx}px ${dy}px 0 ${strokeColor}`);
    }
  }
  if (shadowEnabled) {
    parts.push("2px 3px 4px rgba(0,0,0,0.85)");
  }
  return parts.length > 0 ? parts.join(", ") : undefined;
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
  const [snapGuides, setSnapGuides] = useState<{ x: boolean; y: boolean }>({ x: false, y: false });

  // Icon / Banner Image upload state
  const [iconName, setIconName] = useState("");
  const [iconFile, setIconFile] = useState<File | null>(null);
  const [iconRemoveBg, setIconRemoveBg] = useState(false);

  // Outro upload state
  const [outroName, setOutroName] = useState("");
  const [outroFile, setOutroFile] = useState<File | null>(null);
  const [outroNotice, setOutroNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const outroFileInputRef = useRef<HTMLInputElement | null>(null);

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

  const licenseQuery = useQuery({
    queryKey: ["license-status"],
    queryFn: () => fetchLicenseStatus(false),
    staleTime: 30_000,
  });
  const canUseAiSubtitles = licenseQuery.data?.entitlements?.allow_ai_subtitles ?? true;
  const canUseHdFast = licenseQuery.data?.entitlements?.allow_enhance_hd_fast ?? true;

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
      if (outroFileInputRef.current) outroFileInputRef.current.value = "";
      setDraft((prev) => ({ ...prev, outro_id: created.id }));
      const msg = `Đã tải lên Video Outro '${created.name}' (${created.duration_seconds ? `${created.duration_seconds.toFixed(1)}s` : "đã sẵn sàng"}) và gắn vào Preset hiện tại.`;
      setOutroNotice({ tone: "ok", text: msg });
      setBanner({ tone: "ok", text: msg });
      void queryClient.invalidateQueries({ queryKey: ["studio-outros"] });
    },
    onError: (err: Error) => {
      const msg = err.message || "Không tải được Video Outro lên hệ thống.";
      setOutroNotice({ tone: "error", text: msg });
      setBanner({ tone: "error", text: msg });
    },
  });

  const importOutroFromPathMutation = useMutation({
    mutationFn: importStudioOutroFromPath,
    onSuccess: (created) => {
      setOutroName("");
      setOutroFile(null);
      if (outroFileInputRef.current) outroFileInputRef.current.value = "";
      setDraft((prev) => ({ ...prev, outro_id: created.id }));
      const msg = `Đã thêm Video Outro '${created.name}' (${created.duration_seconds ? `${created.duration_seconds.toFixed(1)}s` : "đã sẵn sàng"}) và gắn vào Preset hiện tại.`;
      setOutroNotice({ tone: "ok", text: msg });
      setBanner({ tone: "ok", text: msg });
      void queryClient.invalidateQueries({ queryKey: ["studio-outros"] });
    },
    onError: (err: Error) => {
      const msg = err.message || "Không đọc được file Video Outro đã chọn.";
      setOutroNotice({ tone: "error", text: msg });
      setBanner({ tone: "error", text: msg });
    },
  });

  const isOutroBusy = uploadOutroMutation.isPending || importOutroFromPathMutation.isPending;

  const handlePickOutroFromComputer = async () => {
    if (!window.desktopApi?.selectVideoFiles || isOutroBusy) return;
    try {
      const picked = await window.desktopApi.selectVideoFiles({
        title: "Chọn file Video Outro (mp4, mov, mkv, webm, avi, m4v)...",
      });
      if (!picked || picked.length === 0) return;
      const firstPath = picked[0];
      const baseName =
        firstPath
          .split(/[\\/]/)
          .pop()
          ?.replace(/\.[^.]+$/, "") || "Video Outro";
      setOutroNotice(null);
      importOutroFromPathMutation.mutate({
        name: outroName.trim() || baseName,
        filePath: firstPath,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Không mở được hộp thoại chọn video.";
      setOutroNotice({ tone: "error", text: msg });
      setBanner({ tone: "error", text: msg });
    }
  };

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
    selectedOverlayId && selectedOverlayId !== VIDEO_LAYER_ID
      ? draft.overlays.find((o) => o.id === selectedOverlayId) ?? null
      : null;
  const isVideoSelected = selectedOverlayId === VIDEO_LAYER_ID;

  const getNextZIndex = (overlays: CanvasOverlayItem[]) =>
    overlays.reduce((acc, o) => Math.max(acc, o.z_index || 0), 0) + 1;

  const resolveOverlayPreviewUrl = (ov: CanvasOverlayItem): string | null => {
    const srcMode = ov.image_source ?? "icon";
    if (srcMode === "icon") {
      const ico = ov.icon_id ? iconById.get(ov.icon_id) : null;
      return ico ? `${backendUrl}${ico.image_url}` : null;
    }
    if (srcMode === "story_cover" && ov.icon_id) {
      const ico = iconById.get(ov.icon_id);
      if (ico) return `${backendUrl}${ico.image_url}`;
    }
    const pct = Math.round((ov.frame_time_percent ?? 5) * 2) / 2;
    const params = new URLSearchParams({ time_percent: String(pct) });
    if (sampleVideoPath) params.set("video_path", sampleVideoPath);
    return `${backendUrl}/api/v1/studio/video-frame?${params.toString()}`;
  };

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
      y_percent: 80,
      opacity: 1,
      z_index: getNextZIndex(draft.overlays),
      text: "Click the\nPINNED LINK\nto read the full story",
      font_size: 56,
      font_name: "Arial Black",
      bold: true,
      italic: true,
      uppercase: false,
      shadow_enabled: true,
      line_height: 1.12,
      text_color: "#FFFFFF",
      bg_color: "#000000",
      bg_opacity: 0,
      border_radius: 12,
      padding_x: 16,
      padding_y: 8,
      stroke_color: "#000000",
      stroke_width: 14,
      max_width_percent: 92,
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
      x_percent: 50,
      y_percent: 25,
      opacity: 1,
      z_index: getNextZIndex(draft.overlays),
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
      image_source: "icon",
      frame_time_percent: 5,
      fit_mode: "cover",
      crop_x_percent: 50,
      crop_y_percent: 50,
      width_percent: 32,
      height_percent: null,
    };
    setDraft((prev) => ({ ...prev, overlays: [...prev.overlays, newItem] }));
    setSelectedOverlayId(newItem.id);
    setActiveTab("overlays");
  };

  const addBannerOverlay = (position: "top" | "bottom") => {
    const heightPct = position === "top" ? 13 : 25;
    const yPct = position === "top" ? heightPct / 2 : 100 - heightPct / 2;
    const newItem: CanvasOverlayItem = {
      id: `banner_${position}_${Date.now()}`,
      kind: "icon",
      x_percent: 50,
      y_percent: yPct,
      opacity: 1,
      z_index: getNextZIndex(draft.overlays),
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
      max_width_percent: 100,
      fixed_width: false,
      icon_id: icons[0]?.id ?? null,
      image_source: "video_frame",
      frame_time_percent: position === "top" ? 5 : 85,
      fit_mode: "cover",
      crop_x_percent: 50,
      crop_y_percent: 35,
      width_percent: 100,
      height_percent: heightPct,
    };
    setDraft((prev) => ({ ...prev, overlays: [...prev.overlays, newItem] }));
    setSelectedOverlayId(newItem.id);
    setActiveTab("overlays");
  };

  const applyThreeTierTemplate = () => {
    const now = Date.now();
    const topBanner: CanvasOverlayItem = {
      id: `banner_top_${now}`,
      kind: "icon",
      x_percent: 50,
      y_percent: 6.5,
      opacity: 1,
      z_index: 1,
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
      max_width_percent: 100,
      fixed_width: false,
      icon_id: icons[0]?.id ?? null,
      image_source: "video_frame",
      frame_time_percent: 5,
      fit_mode: "cover",
      crop_x_percent: 50,
      crop_y_percent: 30,
      width_percent: 100,
      height_percent: 13,
    };
    const bottomBanner: CanvasOverlayItem = {
      id: `banner_bottom_${now + 1}`,
      kind: "icon",
      x_percent: 50,
      y_percent: 87.5,
      opacity: 1,
      z_index: 2,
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
      max_width_percent: 100,
      fixed_width: false,
      icon_id: icons[1]?.id ?? icons[0]?.id ?? null,
      image_source: "video_frame",
      frame_time_percent: 85,
      fit_mode: "cover",
      crop_x_percent: 50,
      crop_y_percent: 35,
      width_percent: 100,
      height_percent: 25,
    };
    const ctaText: CanvasOverlayItem = {
      id: `cta_text_${now + 2}`,
      kind: "text",
      x_percent: 50,
      y_percent: 81,
      opacity: 1,
      z_index: 5,
      text: "Click the\nPINNED LINK\nto read the full story",
      font_size: 56,
      font_name: "Arial Black",
      bold: true,
      italic: true,
      uppercase: false,
      shadow_enabled: true,
      line_height: 1.1,
      text_color: "#FFFFFF",
      bg_color: "#000000",
      bg_opacity: 0,
      border_radius: 0,
      padding_x: 16,
      padding_y: 8,
      stroke_color: "#000000",
      stroke_width: 14,
      max_width_percent: 94,
      fixed_width: false,
      width_percent: 40,
      height_percent: null,
    };
    setDraft((prev) => ({
      ...prev,
      overlays: [topBanner, bottomBanner, ctaText],
    }));
    setSelectedOverlayId(ctaText.id);
    setActiveTab("overlays");
    setBanner({
      tone: "ok",
      text: "Đã áp dụng Mẫu 3 tầng (Ảnh trên + Video giữa + Ảnh dưới + CTA). Bạn có thể kéo thả trực tiếp Video, Ảnh, Text trên khung preview!",
    });
  };

  const duplicateOverlay = (id: string) => {
    const src = draft.overlays.find((o) => o.id === id);
    if (!src) return;
    const copy: CanvasOverlayItem = {
      ...src,
      id: `${src.kind}_${Date.now()}`,
      y_percent: Math.min(95, src.y_percent + 5),
      z_index: getNextZIndex(draft.overlays),
    };
    setDraft((prev) => ({ ...prev, overlays: [...prev.overlays, copy] }));
    setSelectedOverlayId(copy.id);
  };

  const moveOverlayLayer = (id: string, direction: "up" | "down") => {
    setDraft((prev) => {
      const sorted = [...prev.overlays].sort((a, b) => a.z_index - b.z_index);
      const idx = sorted.findIndex((o) => o.id === id);
      if (idx === -1) return prev;
      const swapIdx = direction === "up" ? idx + 1 : idx - 1;
      if (swapIdx < 0 || swapIdx >= sorted.length) return prev;
      [sorted[idx], sorted[swapIdx]] = [sorted[swapIdx], sorted[idx]];
      const reindexed = sorted.map((o, i) => ({ ...o, z_index: i + 1 }));
      return { ...prev, overlays: reindexed };
    });
  };

  const removeOverlay = (id: string) => {
    setDraft((prev) => ({ ...prev, overlays: prev.overlays.filter((o) => o.id !== id) }));
    if (selectedOverlayId === id) setSelectedOverlayId(null);
  };

  // Window-level pointer move/up while dragging or resizing on Canvas (CapCut-style Video + Image + Text)
  useEffect(() => {
    if (!dragState) return;

    const onMove = (e: PointerEvent) => {
      if (!canvasRef.current) return;
      const rect = canvasRef.current.getBoundingClientRect();

      if (dragState.mode === "move-video") {
        const dxPct = ((e.clientX - dragState.startClientX) / rect.width) * 100;
        const dyPct = ((e.clientY - dragState.startClientY) / rect.height) * 100;
        let nextX = Math.max(-100, Math.min(100, dragState.startOffsetX + dxPct));
        let nextY = Math.max(-100, Math.min(100, dragState.startOffsetY + dyPct));
        const snapX = Math.abs(nextX) <= 1.8;
        const snapY = Math.abs(nextY) <= 1.8;
        if (snapX) nextX = 0;
        if (snapY) nextY = 0;
        setSnapGuides({ x: snapX, y: snapY });
        setDraft((prev) => ({
          ...prev,
          offset_x_percent: Math.round(nextX * 10) / 10,
          offset_y_percent: Math.round(nextY * 10) / 10,
        }));
        return;
      }

      if (dragState.mode === "resize-video-corner") {
        const curDist = Math.max(
          10,
          Math.hypot(e.clientX - dragState.centerX, e.clientY - dragState.centerY),
        );
        const ratio = curDist / Math.max(10, dragState.startDist);
        const nextZoom = Math.max(30, Math.min(300, Math.round(dragState.startZoom * ratio)));
        setDraft((prev) => ({ ...prev, zoom_percent: nextZoom }));
        return;
      }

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
        const dxPct = ((e.clientX - dragState.startClientX) / rect.width) * 100;
        const dyPct = ((e.clientY - dragState.startClientY) / rect.height) * 100;
        let nextX = Math.max(0, Math.min(100, dragState.startX + dxPct));
        let nextY = Math.max(0, Math.min(100, dragState.startY + dyPct));
        const snapX = Math.abs(nextX - 50) <= 1.8;
        const snapY = Math.abs(nextY - 50) <= 1.8;
        if (snapX) nextX = 50;
        if (snapY) nextY = 50;
        // Snap full-width banners cleanly to top/bottom edge
        const curOv = draft.overlays.find((o) => o.id === dragState.id);
        if (curOv && curOv.kind === "icon" && curOv.height_percent != null) {
          const halfH = curOv.height_percent / 2;
          if (Math.abs(nextY - halfH) <= 1.8) nextY = halfH;
          if (Math.abs(nextY - (100 - halfH)) <= 1.8) nextY = 100 - halfH;
        }
        setSnapGuides({ x: snapX, y: snapY });
        updateOverlay(dragState.id, {
          x_percent: Math.round(nextX * 10) / 10,
          y_percent: Math.round(nextY * 10) / 10,
        });
        return;
      }

      if (dragState.mode === "resize-text-width") {
        const dxPx = e.clientX - dragState.startClientX;
        const signedDx = dragState.side === "right" ? dxPx : -dxPx;
        const deltaPct = (signedDx * 2 / rect.width) * 100;
        const nextW = Math.max(15, Math.min(100, Math.round((dragState.startWidthPct + deltaPct) * 10) / 10));
        updateOverlay(dragState.id, { max_width_percent: nextW, fixed_width: true });
        return;
      }

      if (dragState.mode === "resize-text-scale") {
        const curDist = Math.max(
          10,
          Math.hypot(e.clientX - dragState.centerX, e.clientY - dragState.centerY),
        );
        const ratio = curDist / Math.max(10, dragState.startDist);
        const nextFont = Math.max(14, Math.min(180, Math.round(dragState.startFontSize * ratio)));
        const patch: Partial<CanvasOverlayItem> = { font_size: nextFont };
        if (dragState.wasFixedWidth) {
          patch.max_width_percent = Math.max(
            15,
            Math.min(100, Math.round(dragState.startWidthPct * ratio * 10) / 10),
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
        const nextW = Math.max(4, Math.min(100, Math.round(dragState.startWidthPct * ratio * 10) / 10));
        const nextH =
          dragState.startHeightPct != null
            ? Math.max(4, Math.min(100, Math.round(dragState.startHeightPct * ratio * 10) / 10))
            : null;
        updateOverlay(dragState.id, { width_percent: nextW, height_percent: nextH });
        return;
      }

      if (dragState.mode === "resize-icon-x") {
        const dxPx = e.clientX - dragState.startClientX;
        const signedDx = dragState.side === "right" ? dxPx : -dxPx;
        const deltaPct = (signedDx * 2 / rect.width) * 100;
        const nextW = Math.max(4, Math.min(100, Math.round((dragState.startWidthPct + deltaPct) * 10) / 10));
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
        const nextH = Math.max(4, Math.min(100, Math.round((dragState.startHeightPct + deltaPct) * 10) / 10));
        updateOverlay(dragState.id, { height_percent: nextH });
      }
    };

    const onUp = () => {
      setDragState(null);
      setSnapGuides({ x: false, y: false });
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [dragState, draft.overlays]);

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
  const exp = draft.export_config;
  const updateExport = (patch: Partial<VideoEditExportConfig>) => {
    setDraft((prev) => ({
      ...prev,
      export_config: { ...prev.export_config, ...patch },
    }));
  };

  const hasColorAdjust =
    Math.abs(exp.brightness) > 0.005 ||
    Math.abs(exp.contrast - 1) > 0.005 ||
    Math.abs(exp.saturation - 1) > 0.005 ||
    exp.vignette_strength > 0.5;
  const hasTransformCustom =
    draft.zoom_percent !== 100 ||
    draft.offset_x_percent !== 0 ||
    draft.offset_y_percent !== 0 ||
    draft.speed !== 1 ||
    exp.horizontal_flip ||
    exp.motion_zoom_mode !== "none" ||
    exp.trim_start_seconds > 0 ||
    exp.trim_end_seconds > 0 ||
    exp.fade_in_seconds > 0 ||
    exp.fade_out_seconds > 0 ||
    draft.outro_id != null;
  const hasAudioCustom =
    exp.audio_volume_percent !== 100 ||
    exp.audio_normalize_loudness ||
    exp.audio_voice_clarity;
  const hasExportCustom =
    exp.target_fps !== "auto" ||
    exp.output_resolution !== "source" ||
    exp.quality_cq_crf !== 20 ||
    exp.strip_metadata ||
    draft.enhance_mode !== "none";

  const liveVideoCssFilter = [
    Math.abs(exp.brightness) > 0.005 ? `brightness(${(1 + exp.brightness * 1.4).toFixed(2)})` : "",
    Math.abs(exp.contrast - 1) > 0.005 ? `contrast(${exp.contrast.toFixed(2)})` : "",
    Math.abs(exp.saturation - 1) > 0.005 ? `saturate(${exp.saturation.toFixed(2)})` : "",
  ]
    .filter(Boolean)
    .join(" ");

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
      <div className="grid gap-4 xl:grid-cols-[235px_1fr_390px]">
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
                        {p.export_config && p.export_config.target_fps !== "auto" && (
                          <span className="rounded bg-cyan-500/15 px-1 py-0.5 text-cyan-300">
                            {p.export_config.target_fps}fps
                          </span>
                        )}
                        {p.export_config && p.export_config.output_resolution !== "source" && (
                          <span className="rounded bg-indigo-500/15 px-1 py-0.5 text-indigo-300">
                            {p.export_config.output_resolution === "1080x1920" ? "1080p" : "720p"}
                          </span>
                        )}
                        {p.export_config && p.export_config.horizontal_flip && (
                          <span className="rounded bg-purple-500/15 px-1 py-0.5 text-purple-300">
                            Flip
                          </span>
                        )}
                        {p.export_config && p.export_config.strip_metadata && (
                          <span className="rounded bg-emerald-500/15 px-1 py-0.5 text-emerald-300">
                            Clean Meta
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

          {/* 9:16 Interactive Canvas Stage (CapCut-style: Video + Images/Banners + Text draggable & resizable) */}
          <div
            ref={canvasRef}
            onClick={() => setSelectedOverlayId(null)}
            className="relative aspect-[9/16] w-[315px] select-none overflow-hidden rounded-2xl border-2 border-zinc-700 bg-black shadow-2xl"
          >
            {/* Background layer when video is moved or shrunk */}
            {draft.background_mode === "blur" && (
              <img
                src={framePreviewUrl}
                alt=""
                draggable={false}
                className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-80 blur-xl"
              />
            )}

            {/* Interactive Main Video Layer (Drag X/Y + 4 Corner Zoom Handles like CapCut) */}
            <div
              onPointerDown={(e) => {
                e.stopPropagation();
                setSelectedOverlayId(VIDEO_LAYER_ID);
                setDragState({
                  mode: "move-video",
                  startClientX: e.clientX,
                  startClientY: e.clientY,
                  startOffsetX: draft.offset_x_percent,
                  startOffsetY: draft.offset_y_percent,
                });
              }}
              onDoubleClick={(e) => {
                e.stopPropagation();
                setDraft((p) => ({
                  ...p,
                  zoom_percent: 100,
                  offset_x_percent: 0,
                  offset_y_percent: 0,
                }));
              }}
              onClick={(e) => e.stopPropagation()}
              title="Kéo thả để di chuyển Video chính · Kéo 4 góc để phóng to/thu nhỏ · Nhấp đúp để đặt lại"
              style={{
                left: `${50 + draft.offset_x_percent}%`,
                top: `${50 + draft.offset_y_percent}%`,
                width: `${draft.zoom_percent}%`,
                height: `${draft.zoom_percent}%`,
                transform: "translate(-50%, -50%)",
                zIndex: 5,
              }}
              className={`absolute cursor-move ${
                isVideoSelected
                  ? "ring-2 ring-cyan-400/90"
                  : "hover:ring-1 hover:ring-cyan-300/40"
              }`}
            >
              <img
                key={framePreviewUrl}
                src={framePreviewUrl}
                alt="Canvas preview"
                draggable={false}
                style={{
                  transform: exp.horizontal_flip ? "scaleX(-1)" : undefined,
                  filter: liveVideoCssFilter || undefined,
                }}
                className="pointer-events-none h-full w-full object-contain"
              />
              {exp.vignette_strength > 0.5 && (
                <div
                  className="pointer-events-none absolute inset-0"
                  style={{
                    background: `radial-gradient(circle, rgba(0,0,0,0) 48%, rgba(0,0,0,${Math.min(
                      0.75,
                      (exp.vignette_strength / 100) * 0.72,
                    ).toFixed(2)}) 100%)`,
                  }}
                />
              )}
              {isVideoSelected && (
                <>
                  <div className="pointer-events-none absolute left-1.5 top-1.5 rounded bg-cyan-500/90 px-1.5 py-0.5 text-[9px] font-semibold text-black shadow">
                    Video {Math.round(draft.zoom_percent)}%
                  </div>
                  {(
                    [
                      { pos: "-left-1.5 -top-1.5", cursor: "cursor-nwse-resize" },
                      { pos: "-right-1.5 -top-1.5", cursor: "cursor-nesw-resize" },
                      { pos: "-bottom-1.5 -left-1.5", cursor: "cursor-nesw-resize" },
                      { pos: "-bottom-1.5 -right-1.5", cursor: "cursor-nwse-resize" },
                    ] as const
                  ).map((h) => (
                    <div
                      key={h.pos}
                      onPointerDown={(e) => {
                        e.stopPropagation();
                        const parentRect = e.currentTarget.parentElement?.getBoundingClientRect();
                        if (!parentRect) return;
                        const centerX = parentRect.left + parentRect.width / 2;
                        const centerY = parentRect.top + parentRect.height / 2;
                        const startDist = Math.max(
                          10,
                          Math.hypot(e.clientX - centerX, e.clientY - centerY),
                        );
                        setDragState({
                          mode: "resize-video-corner",
                          centerX,
                          centerY,
                          startDist,
                          startZoom: draft.zoom_percent,
                        });
                      }}
                      title="Kéo góc để phóng to / thu nhỏ Video chính"
                      className={`absolute ${h.pos} h-3.5 w-3.5 ${h.cursor} rounded-full border-2 border-cyan-500 bg-white shadow`}
                    />
                  ))}
                </>
              )}
            </div>

            {/* CapCut-style Magnetic Center Alignment Guides */}
            {snapGuides.x && (
              <div className="pointer-events-none absolute inset-y-0 left-1/2 z-50 w-px -translate-x-1/2 bg-amber-400/90 shadow-[0_0_6px_rgba(251,191,36,0.9)]" />
            )}
            {snapGuides.y && (
              <div className="pointer-events-none absolute inset-x-0 top-1/2 z-50 h-px -translate-y-1/2 bg-amber-400/90 shadow-[0_0_6px_rgba(251,191,36,0.9)]" />
            )}

            {/* Draggable & Resizable Text, Banner & Icon Overlays */}
            {draft.overlays.map((ov) => {
              const selected = selectedOverlayId === ov.id;
              const imgPreviewSrc = ov.kind === "icon" ? resolveOverlayPreviewUrl(ov) : null;
              const fitMode: ImageFitMode = ov.fit_mode ?? (ov.height_percent != null ? "stretch" : "contain");
              const imgFitClass =
                ov.height_percent == null
                  ? "object-contain"
                  : fitMode === "cover"
                    ? "object-cover"
                    : fitMode === "contain"
                      ? "object-contain"
                      : "object-fill";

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
                    ? Math.min(100, Math.max(15, (elRect.width / canvasRect.width) * 100))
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
                    ? Math.max(4, Math.min(100, Math.round((elRect.height / canvasRect.height) * 1000) / 10))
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
                    ? Math.max(4, Math.min(100, Math.round((elRect.height / canvasRect.height) * 1000) / 10))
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
                    setDragState({
                      mode: "move-overlay",
                      id: ov.id,
                      startClientX: e.clientX,
                      startClientY: e.clientY,
                      startX: ov.x_percent,
                      startY: ov.y_percent,
                    });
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
                        fontWeight: ov.bold ? 800 : 400,
                        fontStyle: ov.italic ? "italic" : "normal",
                        textTransform: ov.uppercase ? "uppercase" : "none",
                        color: ov.text_color,
                        backgroundColor:
                          ov.bg_color && ov.bg_opacity > 0.01
                            ? hexWithOpacity(ov.bg_color, ov.bg_opacity)
                            : "transparent",
                        borderRadius: `${Math.round(ov.border_radius * previewScale)}px`,
                        padding: `${Math.round(ov.padding_y * previewScale)}px ${Math.round(
                          ov.padding_x * previewScale,
                        )}px`,
                        textShadow: buildTextOutlineShadow(
                          ov.stroke_color,
                          ov.stroke_width * previewScale,
                          ov.shadow_enabled,
                        ),
                        lineHeight: ov.line_height ?? 1.18,
                      }}
                      className="w-full whitespace-pre-wrap break-words text-center"
                    >
                      {ov.text || "Text"}
                    </div>
                  ) : imgPreviewSrc ? (
                    <div
                      className="relative h-full w-full overflow-hidden"
                      style={{
                        borderRadius: `${Math.round((ov.border_radius || 0) * previewScale)}px`,
                      }}
                    >
                      <img
                        src={imgPreviewSrc}
                        alt="Overlay"
                        draggable={false}
                        style={{
                          objectPosition: `${ov.crop_x_percent ?? 50}% ${ov.crop_y_percent ?? 50}%`,
                        }}
                        className={`h-full w-full ${imgFitClass}`}
                      />
                      {selected && (
                        <div className="pointer-events-none absolute left-1 top-1 rounded bg-black/75 px-1.5 py-0.5 text-[9px] font-medium text-amber-300">
                          {ov.image_source === "video_frame"
                            ? `Frame ${Math.round(ov.frame_time_percent ?? 5)}%`
                            : ov.image_source === "story_cover"
                              ? "Ảnh bìa Auto"
                              : "Ảnh tĩnh"}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="flex h-full w-full items-center justify-center rounded border border-dashed border-amber-400/70 bg-amber-500/15 px-2 py-2 text-center text-[10px] text-amber-200">
                      Chọn ảnh ở bảng bên phải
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
            <div className="pointer-events-none absolute bottom-2 left-2 right-2 flex flex-wrap gap-1 text-[9px]">
              <span className="rounded bg-black/75 px-1.5 py-0.5 text-zinc-200">
                Zoom {Math.round(draft.zoom_percent)}%
              </span>
              <span className="rounded bg-black/75 px-1.5 py-0.5 text-zinc-200">
                {draft.speed.toFixed(2)}x
              </span>
              {exp.target_fps !== "auto" && (
                <span className="rounded bg-cyan-600/85 px-1.5 py-0.5 font-medium text-white">
                  {exp.target_fps}fps
                </span>
              )}
              {exp.output_resolution !== "source" && (
                <span className="rounded bg-indigo-600/85 px-1.5 py-0.5 font-medium text-white">
                  {exp.output_resolution}
                </span>
              )}
              <span className="rounded bg-black/75 px-1.5 py-0.5 text-zinc-200">
                CQ {exp.quality_cq_crf}
              </span>
              {exp.strip_metadata && (
                <span className="rounded bg-emerald-700/85 px-1.5 py-0.5 font-medium text-white">
                  Clean Meta
                </span>
              )}
              {exp.horizontal_flip && (
                <span className="rounded bg-purple-600/85 px-1.5 py-0.5 font-medium text-white">
                  Lật ngang
                </span>
              )}
              {exp.motion_zoom_mode !== "none" && (
                <span className="rounded bg-amber-600/85 px-1.5 py-0.5 font-medium text-white">
                  {exp.motion_zoom_mode === "zoom_in" ? "Zoom In" : "Zoom Out"} {exp.motion_zoom_percent}%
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

        {/* Column 3: Reorganized 6-Tab Property Inspector */}
        <div className="flex flex-col rounded-xl border border-zinc-800 bg-zinc-900/50">
          {/* Inspector Tabs (Clean 2x3 segmented grid with active indicator dots) */}
          <div className="grid grid-cols-3 gap-1 border-b border-zinc-800 p-2 text-[11px]">
            {(
              [
                { id: "filter", label: "Màu sắc", icon: Palette, activeDot: draft.filter_id !== null || hasColorAdjust },
                { id: "transform", label: "Khung & Dựng", icon: Sliders, activeDot: hasTransformCustom },
                { id: "audio", label: "Âm thanh", icon: Volume2, activeDot: hasAudioCustom },
                { id: "subtitle", label: "Phụ đề", icon: Subtitles, activeDot: draft.subtitle_enabled },
                { id: "overlays", label: "Lớp phủ", icon: Layers, activeDot: draft.overlays.length > 0 },
                { id: "export", label: "Xuất & Nét", icon: Sparkles, activeDot: hasExportCustom },
              ] as const
            ).map((t) => {
              const Icon = t.icon;
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`relative flex items-center justify-center gap-1.5 rounded-lg px-2 py-2 font-medium transition ${
                    active
                      ? "bg-indigo-600 text-white shadow-sm"
                      : "bg-zinc-950/60 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{t.label}</span>
                  {t.activeDot && (
                    <span
                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                        active ? "bg-emerald-300" : "bg-emerald-400"
                      }`}
                    />
                  )}
                </button>
              );
            })}
          </div>

          {/* Inspector Body */}
          <div className="max-h-[600px] flex-1 space-y-4 overflow-y-auto p-4 text-xs">
            {/* TAB 1: COLOR FILTER & COLOR GRADING */}
            {activeTab === "filter" && (
              <div className="space-y-4">
                {/* Basic Color Grading Card */}
                <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-amber-300">
                      Tinh chỉnh màu nhanh
                    </span>
                    {hasColorAdjust && (
                      <button
                        type="button"
                        onClick={() =>
                          updateExport({
                            brightness: 0,
                            contrast: 1,
                            saturation: 1,
                            vignette_strength: 0,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-700"
                      >
                        <RotateCcw className="h-2.5 w-2.5" />
                        Reset
                      </button>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Độ sáng</span>
                        <span className="font-mono text-zinc-200">
                          {exp.brightness > 0 ? `+${Math.round(exp.brightness * 100)}` : Math.round(exp.brightness * 100)}%
                        </span>
                      </div>
                      <input
                        type="range"
                        min={-0.25}
                        max={0.25}
                        step={0.01}
                        value={exp.brightness}
                        onChange={(e) => updateExport({ brightness: Number(e.target.value) })}
                        className="w-full accent-amber-400"
                      />
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Tương phản</span>
                        <span className="font-mono text-zinc-200">{Math.round(exp.contrast * 100)}%</span>
                      </div>
                      <input
                        type="range"
                        min={0.7}
                        max={1.4}
                        step={0.02}
                        value={exp.contrast}
                        onChange={(e) => updateExport({ contrast: Number(e.target.value) })}
                        className="w-full accent-amber-400"
                      />
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Bão hòa màu</span>
                        <span className="font-mono text-zinc-200">{Math.round(exp.saturation * 100)}%</span>
                      </div>
                      <input
                        type="range"
                        min={0.5}
                        max={1.6}
                        step={0.02}
                        value={exp.saturation}
                        onChange={(e) => updateExport({ saturation: Number(e.target.value) })}
                        className="w-full accent-amber-400"
                      />
                    </div>

                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Vignette (4 góc)</span>
                        <span className="font-mono text-zinc-200">{Math.round(exp.vignette_strength)}%</span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={100}
                        step={5}
                        value={exp.vignette_strength}
                        onChange={(e) => updateExport({ vignette_strength: Number(e.target.value) })}
                        className="w-full accent-amber-400"
                      />
                    </div>
                  </div>
                </div>

                {/* 3D LUT Filter Picker */}
                <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-zinc-300">
                      Bộ lọc màu 3D LUT ({filters.length})
                    </span>
                    <span className="font-mono text-[11px] text-amber-300">{draft.filter_intensity}%</span>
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
              </div>
            )}

            {/* TAB 2: TRANSFORM, MOTION, TRIM/FADE & OUTRO */}
            {activeTab === "transform" && (
              <div className="space-y-3.5">
                {/* Section A: 2D Frame Layout & Flip */}
                <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-cyan-300">
                      Bố cục khung hình 2D
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setDraft((p) => ({
                          ...p,
                          zoom_percent: 100,
                          offset_x_percent: 0,
                          offset_y_percent: 0,
                          export_config: { ...p.export_config, horizontal_flip: false },
                        }))
                      }
                      className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-700"
                    >
                      <RotateCcw className="h-2.5 w-2.5" />
                      Reset
                    </button>
                  </div>

                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <span className="text-zinc-300">Zoom / Tỷ lệ video</span>
                      <span className="font-mono text-indigo-300">{Math.round(draft.zoom_percent)}%</span>
                    </div>
                    <input
                      type="range"
                      min={30}
                      max={300}
                      step={1}
                      value={draft.zoom_percent}
                      onChange={(e) =>
                        setDraft((p) => ({ ...p, zoom_percent: Number(e.target.value) }))
                      }
                      className="w-full accent-indigo-500"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Dịch ngang (X)</span>
                        <span className="font-mono text-indigo-300">
                          {draft.offset_x_percent > 0 ? `+${draft.offset_x_percent}` : draft.offset_x_percent}%
                        </span>
                      </div>
                      <input
                        type="range"
                        min={-100}
                        max={100}
                        step={1}
                        value={draft.offset_x_percent}
                        onChange={(e) =>
                          setDraft((p) => ({ ...p, offset_x_percent: Number(e.target.value) }))
                        }
                        className="w-full accent-indigo-500"
                      />
                    </div>
                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Dịch dọc (Y)</span>
                        <span className="font-mono text-indigo-300">
                          {draft.offset_y_percent > 0 ? `+${draft.offset_y_percent}` : draft.offset_y_percent}%
                        </span>
                      </div>
                      <input
                        type="range"
                        min={-100}
                        max={100}
                        step={1}
                        value={draft.offset_y_percent}
                        onChange={(e) =>
                          setDraft((p) => ({ ...p, offset_y_percent: Number(e.target.value) }))
                        }
                        className="w-full accent-indigo-500"
                      />
                    </div>
                  </div>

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
                        className={`rounded-lg border py-1.5 text-[11px] font-medium ${
                          draft.background_mode === m.id
                            ? "border-indigo-500 bg-indigo-500/20 text-white"
                            : "border-zinc-800 bg-zinc-900 text-zinc-400"
                        }`}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>

                  <label className="flex cursor-pointer items-center justify-between rounded-lg border border-zinc-800 bg-zinc-900/70 px-2.5 py-2">
                    <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-zinc-200">
                      <FlipHorizontal2 className="h-3.5 w-3.5 text-purple-400" />
                      Lật ngang video (không lật chữ/phụ đề)
                    </span>
                    <input
                      type="checkbox"
                      checked={exp.horizontal_flip}
                      onChange={(e) => updateExport({ horizontal_flip: e.target.checked })}
                      className="h-4 w-4 accent-purple-500"
                    />
                  </label>
                </div>

                {/* Section B: Speed, Slow Zoom (Ken Burns), Trim & Fade */}
                <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-emerald-300">
                    <Scissors className="h-3.5 w-3.5" />
                    Nhịp độ, Chuyển động &amp; Cắt ghép
                  </div>

                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <span className="text-zinc-300">Tốc độ phát (Speed)</span>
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
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {[0.75, 0.95, 1.0, 1.05, 1.15, 1.25, 1.5].map((sp) => (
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

                  <div className="space-y-1.5">
                    <span className="text-[11px] text-zinc-300">Chuyển động khung hình nhẹ (Ken Burns)</span>
                    <div className="grid grid-cols-3 gap-1.5">
                      {(
                        [
                          { id: "none", label: "Tắt" },
                          { id: "zoom_in", label: "Zoom vào" },
                          { id: "zoom_out", label: "Zoom ra" },
                        ] as { id: MotionZoomMode; label: string }[]
                      ).map((mz) => (
                        <button
                          key={mz.id}
                          type="button"
                          onClick={() => updateExport({ motion_zoom_mode: mz.id })}
                          className={`rounded-lg border py-1.5 text-[11px] font-medium ${
                            exp.motion_zoom_mode === mz.id
                              ? "border-amber-500 bg-amber-500/20 text-white"
                              : "border-zinc-800 bg-zinc-900 text-zinc-400"
                          }`}
                        >
                          {mz.label}
                        </button>
                      ))}
                    </div>
                    {exp.motion_zoom_mode !== "none" && (
                      <div className="space-y-1 pt-1">
                        <div className="flex justify-between text-[11px]">
                          <span className="text-zinc-400">Biên độ chuyển động</span>
                          <span className="font-mono text-amber-300">{exp.motion_zoom_percent}%</span>
                        </div>
                        <input
                          type="range"
                          min={2}
                          max={15}
                          step={1}
                          value={exp.motion_zoom_percent}
                          onChange={(e) => updateExport({ motion_zoom_percent: Number(e.target.value) })}
                          className="w-full accent-amber-500"
                        />
                      </div>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-2.5">
                    <div className="space-y-1">
                      <label className="text-[11px] text-zinc-400">Cắt đầu (giây)</label>
                      <input
                        type="number"
                        min={0}
                        max={60}
                        step={0.2}
                        value={exp.trim_start_seconds}
                        onChange={(e) =>
                          updateExport({ trim_start_seconds: Math.max(0, Math.min(60, Number(e.target.value) || 0)) })
                        }
                        className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-white"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="text-[11px] text-zinc-400">Cắt đuôi (giây)</label>
                      <input
                        type="number"
                        min={0}
                        max={60}
                        step={0.2}
                        value={exp.trim_end_seconds}
                        onChange={(e) =>
                          updateExport({ trim_end_seconds: Math.max(0, Math.min(60, Number(e.target.value) || 0)) })
                        }
                        className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-white"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="text-[11px] text-zinc-400">Fade In đầu (giây)</label>
                      <input
                        type="number"
                        min={0}
                        max={3}
                        step={0.1}
                        value={exp.fade_in_seconds}
                        onChange={(e) =>
                          updateExport({ fade_in_seconds: Math.max(0, Math.min(3, Number(e.target.value) || 0)) })
                        }
                        className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-white"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="text-[11px] text-zinc-400">Fade Out cuối (giây)</label>
                      <input
                        type="number"
                        min={0}
                        max={3}
                        step={0.1}
                        value={exp.fade_out_seconds}
                        onChange={(e) =>
                          updateExport({ fade_out_seconds: Math.max(0, Math.min(3, Number(e.target.value) || 0)) })
                        }
                        className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-white"
                      />
                    </div>
                  </div>
                </div>

                {/* Section C: Video Outro Upload & Picker */}
                <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-fuchsia-300">
                      Video Outro (ghép cuối)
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
                  <div className="space-y-2 rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5">
                    {outroNotice && (
                      <div
                        className={`rounded-md border px-2.5 py-1.5 text-[11px] leading-relaxed ${
                          outroNotice.tone === "ok"
                            ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                            : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                        }`}
                      >
                        {outroNotice.text}
                      </div>
                    )}

                    <input
                      type="text"
                      value={outroName}
                      onChange={(e) => setOutroName(e.target.value)}
                      placeholder="Tên đoạn Outro (để trống sẽ tự lấy theo tên file)..."
                      className="w-full rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-white"
                    />

                    {typeof window !== "undefined" && window.desktopApi?.selectVideoFiles && (
                      <button
                        type="button"
                        disabled={isOutroBusy}
                        onClick={() => void handlePickOutroFromComputer()}
                        className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-fuchsia-500/50 bg-fuchsia-600/90 px-3 py-1.5 text-[11px] font-semibold text-white transition hover:bg-fuchsia-500 disabled:opacity-50"
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        {importOutroFromPathMutation.isPending
                          ? "Đang nhập Video Outro..."
                          : "Chọn & Tải Video Outro từ máy..."}
                      </button>
                    )}

                    <div className="space-y-1.5 pt-0.5">
                      <input
                        ref={outroFileInputRef}
                        type="file"
                        accept="video/*,.mp4,.mov,.mkv,.webm,.avi,.m4v"
                        onClick={(e) => {
                          e.currentTarget.value = "";
                        }}
                        onChange={(e) => {
                          const f = e.target.files?.[0] ?? null;
                          setOutroFile(f);
                          setOutroNotice(null);
                          if (f && !outroName.trim()) {
                            setOutroName(f.name.replace(/\.[^.]+$/, ""));
                          }
                        }}
                        className="block w-full text-[11px] text-zinc-300 file:mr-2 file:rounded file:border-0 file:bg-zinc-800 file:px-2.5 file:py-1 file:text-[11px] file:text-white"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[10px] text-zinc-400">
                          {outroFile
                            ? `Đã chọn: ${outroFile.name} (${(outroFile.size / (1024 * 1024)).toFixed(1)} MB)`
                            : "Hoặc chọn file thủ công ở trên rồi bấm Tải Outro"}
                        </span>
                        <button
                          type="button"
                          disabled={!outroFile || isOutroBusy}
                          onClick={() => {
                            if (!outroFile) return;
                            setOutroNotice(null);
                            uploadOutroMutation.mutate({
                              name: outroName.trim() || outroFile.name.replace(/\.[^.]+$/, ""),
                              file: outroFile,
                            });
                          }}
                          className="inline-flex shrink-0 items-center gap-1 rounded bg-zinc-700 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-fuchsia-600 disabled:opacity-40"
                        >
                          <Upload className="h-3 w-3" />
                          {uploadOutroMutation.isPending ? "Đang tải..." : "Tải Outro"}
                        </button>
                      </div>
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
                          : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:border-zinc-700"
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
                              : "border-zinc-800 bg-zinc-900 hover:border-zinc-700"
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

            {/* TAB 3: AUDIO POST-PRODUCTION */}
            {activeTab === "audio" && (
              <div className="space-y-3.5">
                <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-sky-300">
                      Âm lượng &amp; Chuẩn hóa âm thanh
                    </span>
                    {hasAudioCustom && (
                      <button
                        type="button"
                        onClick={() =>
                          updateExport({
                            audio_volume_percent: 100,
                            audio_normalize_loudness: false,
                            audio_voice_clarity: false,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-700"
                      >
                        <RotateCcw className="h-2.5 w-2.5" />
                        Reset
                      </button>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex justify-between">
                      <span className="text-zinc-300">Âm lượng tiếng gốc</span>
                      <span className="font-mono text-sky-300">
                        {exp.audio_volume_percent === 0 ? "Tắt tiếng (0%)" : `${exp.audio_volume_percent}%`}
                      </span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={200}
                      step={5}
                      value={exp.audio_volume_percent}
                      onChange={(e) => updateExport({ audio_volume_percent: Number(e.target.value) })}
                      className="w-full accent-sky-500"
                    />
                    <div className="flex flex-wrap gap-1.5">
                      {[0, 75, 100, 125, 150].map((v) => (
                        <button
                          key={v}
                          type="button"
                          onClick={() => updateExport({ audio_volume_percent: v })}
                          className={`rounded px-2 py-0.5 text-[10px] ${
                            exp.audio_volume_percent === v
                              ? "bg-sky-600 text-white"
                              : "bg-zinc-800 text-zinc-400 hover:text-white"
                          }`}
                        >
                          {v === 0 ? "Tắt" : `${v}%`}
                        </button>
                      ))}
                    </div>
                  </div>

                  <label className="flex cursor-pointer items-start justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/70 p-2.5">
                    <div>
                      <div className="font-medium text-white">Chuẩn hóa âm lượng Reels (-14 LUFS)</div>
                      <div className="mt-0.5 text-[10px] text-zinc-400">
                        Dùng FFmpeg <code>loudnorm</code> giữ âm lượng đều, không quá nhỏ hay vỡ tiếng trên điện thoại.
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={exp.audio_normalize_loudness}
                      onChange={(e) => updateExport({ audio_normalize_loudness: e.target.checked })}
                      className="mt-0.5 h-4 w-4 accent-sky-500"
                    />
                  </label>

                  <label className="flex cursor-pointer items-start justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/70 p-2.5">
                    <div>
                      <div className="font-medium text-white">Làm trong thoại nhẹ (Voice Clarity)</div>
                      <div className="mt-0.5 text-[10px] text-zinc-400">
                        Cắt ù nền thấp (80Hz) + nén động nhẹ giúp giọng kể chuyện rõ và dễ nghe hơn.
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={exp.audio_voice_clarity}
                      onChange={(e) => updateExport({ audio_voice_clarity: e.target.checked })}
                      className="mt-0.5 h-4 w-4 accent-sky-500"
                    />
                  </label>
                </div>
              </div>
            )}

            {/* TAB 6: EXPORT SETTINGS & ENHANCE / UPSCALE */}
            {activeTab === "export" && (
              <div className="space-y-3.5">
                {/* Quick 1-click Export Profiles */}
                <div className="space-y-2 rounded-xl border border-indigo-500/25 bg-indigo-950/15 p-3">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-indigo-300">
                    Mẫu chuẩn hóa nhanh (1-Click)
                  </div>
                  <div className="grid grid-cols-3 gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        setDraft((p) => ({
                          ...p,
                          enhance_mode: "hd_fast",
                          export_config: {
                            ...p.export_config,
                            target_fps: "30",
                            output_resolution: "1080x1920",
                            quality_cq_crf: 20,
                            strip_metadata: true,
                            audio_normalize_loudness: true,
                          },
                        }))
                      }
                      className="rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2 py-2 text-left text-[10px] hover:bg-indigo-500/25"
                    >
                      <div className="font-semibold text-white">Reels Chuẩn</div>
                      <div className="mt-0.5 text-zinc-300">1080p · 30fps · CQ20</div>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setDraft((p) => ({
                          ...p,
                          enhance_mode: "hd_fast",
                          export_config: {
                            ...p.export_config,
                            target_fps: "60",
                            output_resolution: "1080x1920",
                            quality_cq_crf: 18,
                            strip_metadata: true,
                          },
                        }))
                      }
                      className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2 py-2 text-left text-[10px] hover:bg-cyan-500/20"
                    >
                      <div className="font-semibold text-white">Siêu Mượt</div>
                      <div className="mt-0.5 text-zinc-300">1080p · 60fps · CQ18</div>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setDraft((p) => ({
                          ...p,
                          enhance_mode: "none",
                          export_config: {
                            ...p.export_config,
                            target_fps: "auto",
                            output_resolution: "source",
                            quality_cq_crf: 24,
                            strip_metadata: true,
                          },
                        }))
                      }
                      className="rounded-lg border border-zinc-700 bg-zinc-900 px-2 py-2 text-left text-[10px] hover:border-zinc-600"
                    >
                      <div className="font-semibold text-white">Nhanh &amp; Nhẹ</div>
                      <div className="mt-0.5 text-zinc-400">Giữ gốc · CQ24</div>
                    </button>
                  </div>
                </div>

                {/* Output Encoding Controls: FPS, Resolution, CQ/CRF, Strip Metadata */}
                <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-cyan-300">
                    Thông số xuất file MP4
                  </div>

                  {/* FPS */}
                  <div className="space-y-1.5">
                    <span className="text-zinc-300">Chuẩn hóa khung hình (FPS — CFR)</span>
                    <div className="grid grid-cols-4 gap-1.5">
                      {(
                        [
                          { id: "auto", label: "Giữ gốc" },
                          { id: "24", label: "24 fps" },
                          { id: "30", label: "30 fps" },
                          { id: "60", label: "60 fps" },
                        ] as { id: TargetFps; label: string }[]
                      ).map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => updateExport({ target_fps: opt.id })}
                          className={`rounded-lg border py-1.5 text-[11px] font-medium ${
                            exp.target_fps === opt.id
                              ? "border-cyan-500 bg-cyan-500/20 text-white"
                              : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:border-zinc-700"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Resolution */}
                  <div className="space-y-1.5">
                    <span className="text-zinc-300">Khung hình đích (Resolution)</span>
                    <div className="grid grid-cols-3 gap-1.5">
                      {(
                        [
                          { id: "source", label: "Giữ gốc" },
                          { id: "1080x1920", label: "1080×1920" },
                          { id: "720x1280", label: "720×1280" },
                        ] as { id: OutputResolution; label: string }[]
                      ).map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => updateExport({ output_resolution: opt.id })}
                          className={`rounded-lg border py-1.5 text-[11px] font-medium ${
                            exp.output_resolution === opt.id
                              ? "border-indigo-500 bg-indigo-500/20 text-white"
                              : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:border-zinc-700"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* CQ / CRF Quality */}
                  <div className="space-y-1.5">
                    <div className="flex justify-between">
                      <span className="text-zinc-300">Chất lượng nén (CQ / CRF)</span>
                      <span className="font-mono text-emerald-300">
                        {exp.quality_cq_crf}{" "}
                        <span className="text-[10px] text-zinc-400">
                          {exp.quality_cq_crf <= 18
                            ? "(Siêu nét)"
                            : exp.quality_cq_crf <= 21
                              ? "(Rất nét)"
                              : exp.quality_cq_crf <= 24
                                ? "(Cân bằng)"
                                : "(Nhẹ file)"}
                        </span>
                      </span>
                    </div>
                    <input
                      type="range"
                      min={14}
                      max={32}
                      step={1}
                      value={exp.quality_cq_crf}
                      onChange={(e) => updateExport({ quality_cq_crf: Number(e.target.value) })}
                      className="w-full accent-emerald-500"
                    />
                    <div className="grid grid-cols-4 gap-1">
                      {[
                        { val: 18, label: "18 Nét" },
                        { val: 20, label: "20 Chuẩn" },
                        { val: 22, label: "22 Cân bằng" },
                        { val: 25, label: "25 Nhẹ" },
                      ].map((q) => (
                        <button
                          key={q.val}
                          type="button"
                          onClick={() => updateExport({ quality_cq_crf: q.val })}
                          className={`rounded py-1 text-[10px] ${
                            exp.quality_cq_crf === q.val
                              ? "bg-emerald-600 text-white"
                              : "bg-zinc-800 text-zinc-400 hover:text-white"
                          }`}
                        >
                          {q.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Strip Metadata */}
                  <label className="flex cursor-pointer items-start justify-between gap-2 rounded-lg border border-emerald-500/25 bg-emerald-950/15 p-2.5">
                    <div className="flex items-start gap-2">
                      <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                      <div>
                        <div className="font-medium text-emerald-200">Xóa toàn bộ Metadata cũ</div>
                        <div className="mt-0.5 text-[10px] text-zinc-400">
                          Gỡ sạch GPS, tên thiết bị, ngày quay, thông số phần mềm cũ (<code>-map_metadata -1</code>).
                        </div>
                      </div>
                    </div>
                    <input
                      type="checkbox"
                      checked={exp.strip_metadata}
                      onChange={(e) => updateExport({ strip_metadata: e.target.checked })}
                      className="mt-0.5 h-4 w-4 accent-emerald-500"
                    />
                  </label>
                </div>

                {/* Sharpening / AI Upscale */}
                <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-emerald-300">
                    Làm nét &amp; Nâng độ phân giải
                  </div>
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
                          title: `HD Nhanh — FFmpeg CAS (Khuyên dùng)${!canUseHdFast ? " · Khóa theo gói" : ""}`,
                          desc: "Khử nhiễu nén + scale Lanczos 1080p + AMD FidelityFX CAS (~3–5s/video).",
                        },
                        {
                          id: "ai_realesrgan",
                          title: "AI Upscale 2x — Real-ESRGAN (GPU)",
                          desc: "Tái tạo chi tiết sâu qua Vulkan GPU cho video mờ (~20–60s/video).",
                        },
                      ] as { id: EnhanceMode; title: string; desc: string }[]
                    ).map((opt) => {
                      const lockedOpt = opt.id === "hd_fast" && !canUseHdFast;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          disabled={lockedOpt}
                          onClick={() => {
                            if (!lockedOpt) setDraft((p) => ({ ...p, enhance_mode: opt.id }));
                          }}
                          className={`w-full rounded-xl border p-2.5 text-left transition ${
                            lockedOpt
                              ? "cursor-not-allowed border-zinc-800 bg-zinc-900/50 opacity-55"
                              : draft.enhance_mode === opt.id
                                ? "border-emerald-500 bg-emerald-500/10"
                                : "border-zinc-800 bg-zinc-900 hover:border-zinc-700"
                          }`}
                        >
                          <div className="font-medium text-white">{opt.title}</div>
                          <div className="mt-0.5 text-[10px] text-zinc-400">{opt.desc}</div>
                        </button>
                      );
                    })}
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
              </div>
            )}

            {/* TAB 4: OFFLINE ENGLISH SUBTITLES */}
            {activeTab === "subtitle" && (
              <div className="space-y-3">
                <label
                  className={`flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950 p-3 ${
                    canUseAiSubtitles ? "cursor-pointer" : "cursor-not-allowed opacity-60"
                  }`}
                >
                  <div>
                    <div className="flex items-center gap-1.5 font-medium text-white">
                      <span>Tự động tạo Phụ đề (Offline EN)</span>
                      {!canUseAiSubtitles && (
                        <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                          Cần gói Basic+
                        </span>
                      )}
                    </div>
                    <div className="text-[10px] text-zinc-400">
                      {canUseAiSubtitles
                        ? "Nhận diện đoạn có thoại bằng faster-whisper + Silero VAD"
                        : "Gói Dùng thử (Trial) chưa hỗ trợ AI Phụ đề Whisper. Hãy nâng cấp gói Basic trở lên."}
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    disabled={!canUseAiSubtitles}
                    checked={canUseAiSubtitles ? draft.subtitle_enabled : false}
                    onChange={(e) => {
                      if (canUseAiSubtitles) {
                        setDraft((p) => ({ ...p, subtitle_enabled: e.target.checked }));
                      }
                    }}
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

            {/* TAB 5: TEXT, BANNER & IMAGE OVERLAYS (CAPCUT-STYLE LAYERS) */}
            {activeTab === "overlays" && (
              <div className="space-y-3.5">
                {/* 1-Click 3-Tier Reels Template + Quick Add Buttons */}
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={applyThreeTierTemplate}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-amber-500 to-rose-500 px-3 py-2 text-xs font-semibold text-white shadow hover:brightness-110"
                  >
                    <LayoutTemplate className="h-3.5 w-3.5" />
                    ✨ Mẫu 3 tầng + CTA (Ảnh trên · Video giữa · Ảnh dưới)
                  </button>
                  <div className="grid grid-cols-3 gap-1.5">
                    <button
                      type="button"
                      onClick={() => addBannerOverlay("top")}
                      className="inline-flex items-center justify-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2 py-1.5 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20"
                    >
                      <ImageIcon className="h-3 w-3" />+ Banner Trên
                    </button>
                    <button
                      type="button"
                      onClick={() => addBannerOverlay("bottom")}
                      className="inline-flex items-center justify-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2 py-1.5 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20"
                    >
                      <ImageIcon className="h-3 w-3" />+ Banner Dưới
                    </button>
                    <button
                      type="button"
                      onClick={addTextOverlay}
                      className="inline-flex items-center justify-center gap-1 rounded-lg bg-indigo-600 px-2 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-500"
                    >
                      <Type className="h-3 w-3" />+ Text CTA
                    </button>
                  </div>
                </div>

                {/* Layer Stack Manager (CapCut-style Z-index ordering + Video selection) */}
                <div className="space-y-1.5 rounded-xl border border-zinc-800 bg-zinc-950 p-2.5">
                  <div className="flex items-center justify-between text-[11px] font-semibold text-zinc-300">
                    <span className="inline-flex items-center gap-1.5">
                      <Layers className="h-3.5 w-3.5 text-indigo-400" />
                      Các lớp trên Canvas ({draft.overlays.length + 1})
                    </span>
                    <span className="text-[10px] font-normal text-zinc-500">Trên cùng đè dưới</span>
                  </div>
                  <div className="max-h-36 space-y-1 overflow-y-auto pr-0.5">
                    {[...draft.overlays]
                      .sort((a, b) => b.z_index - a.z_index)
                      .map((ov) => {
                        const active = selectedOverlayId === ov.id;
                        const label =
                          ov.kind === "text"
                            ? (ov.text || "Text").replace(/\s+/g, " ").slice(0, 26)
                            : ov.image_source === "video_frame"
                              ? `Ảnh Frame (${Math.round(ov.frame_time_percent ?? 5)}%)`
                              : ov.image_source === "story_cover"
                                ? "Ảnh bìa truyện (Auto)"
                                : icons.find((i) => i.id === ov.icon_id)?.name || "Lớp Ảnh/Banner";
                        return (
                          <div
                            key={ov.id}
                            className={`flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] transition ${
                              active
                                ? "border-indigo-500 bg-indigo-500/15 text-white"
                                : "border-zinc-800/80 bg-zinc-900/70 text-zinc-300 hover:border-zinc-700"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => setSelectedOverlayId(ov.id)}
                              className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                            >
                              {ov.kind === "text" ? (
                                <Type className="h-3 w-3 shrink-0 text-indigo-400" />
                              ) : (
                                <ImageIcon className="h-3 w-3 shrink-0 text-amber-400" />
                              )}
                              <span className="truncate">{label}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => moveOverlayLayer(ov.id, "up")}
                              title="Đưa lên trên"
                              className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            >
                              <ArrowUp className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => moveOverlayLayer(ov.id, "down")}
                              title="Đưa xuống dưới"
                              className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            >
                              <ArrowDown className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => duplicateOverlay(ov.id)}
                              title="Nhân bản lớp"
                              className="rounded p-0.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            >
                              <Copy className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => removeOverlay(ov.id)}
                              title="Xóa lớp"
                              className="rounded p-0.5 text-zinc-400 hover:bg-rose-500/20 hover:text-rose-300"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        );
                      })}
                    <button
                      type="button"
                      onClick={() => setSelectedOverlayId(VIDEO_LAYER_ID)}
                      className={`flex w-full items-center justify-between rounded-lg border px-2 py-1 text-[11px] transition ${
                        isVideoSelected
                          ? "border-cyan-500 bg-cyan-500/15 text-cyan-200"
                          : "border-zinc-800/80 bg-zinc-900/50 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                      }`}
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <Film className="h-3 w-3 text-cyan-400" />
                        Video chính (Kéo thả & Zoom)
                      </span>
                      <span className="font-mono text-[10px]">{Math.round(draft.zoom_percent)}%</span>
                    </button>
                  </div>
                </div>

                {/* Selected Video Layer Quick Inspector */}
                {isVideoSelected && (
                  <div className="space-y-2 rounded-xl border border-cyan-500/40 bg-cyan-500/5 p-3">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-cyan-300">Đang chọn: Video chính</span>
                      <button
                        type="button"
                        onClick={() =>
                          setDraft((p) => ({
                            ...p,
                            zoom_percent: 100,
                            offset_x_percent: 0,
                            offset_y_percent: 0,
                          }))
                        }
                        className="inline-flex items-center gap-1 rounded bg-cyan-500/20 px-2 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-500/30"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Đặt lại
                      </button>
                    </div>
                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-zinc-400">Zoom Video (kéo 4 góc trên Canvas)</span>
                        <span className="font-mono text-white">{Math.round(draft.zoom_percent)}%</span>
                      </div>
                      <input
                        type="range"
                        min={30}
                        max={300}
                        step={1}
                        value={draft.zoom_percent}
                        onChange={(e) =>
                          setDraft((p) => ({ ...p, zoom_percent: Number(e.target.value) }))
                        }
                        className="w-full accent-cyan-400"
                      />
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div className="space-y-0.5">
                        <div className="flex justify-between text-[10px] text-zinc-400">
                          <span>Dịch X</span>
                          <span className="font-mono text-white">{draft.offset_x_percent}%</span>
                        </div>
                        <input
                          type="range"
                          min={-100}
                          max={100}
                          step={1}
                          value={draft.offset_x_percent}
                          onChange={(e) =>
                            setDraft((p) => ({ ...p, offset_x_percent: Number(e.target.value) }))
                          }
                          className="w-full accent-cyan-400"
                        />
                      </div>
                      <div className="space-y-0.5">
                        <div className="flex justify-between text-[10px] text-zinc-400">
                          <span>Dịch Y</span>
                          <span className="font-mono text-white">{draft.offset_y_percent}%</span>
                        </div>
                        <input
                          type="range"
                          min={-100}
                          max={100}
                          step={1}
                          value={draft.offset_y_percent}
                          onChange={(e) =>
                            setDraft((p) => ({ ...p, offset_y_percent: Number(e.target.value) }))
                          }
                          className="w-full accent-cyan-400"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {/* Selected Text / Image Overlay Editor */}
                {selectedOverlay && (
                  <div className="space-y-2.5 rounded-xl border border-indigo-500/40 bg-indigo-500/5 p-3">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-indigo-300">
                        Đang chọn:{" "}
                        {selectedOverlay.kind === "text" ? "Lớp Text" : "Lớp Ảnh / Banner"}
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

                    {/* Display Time Window (Optional Hook / CTA timing) */}
                    <div className="space-y-1.5 rounded-lg border border-zinc-800 bg-zinc-950/80 p-2">
                      <div className="flex items-center justify-between text-[10px]">
                        <span className="inline-flex items-center gap-1 font-medium text-zinc-300">
                          <Clock className="h-3 w-3 text-amber-400" />
                          Thời gian hiện lớp (trống = suốt video)
                        </span>
                        <div className="flex gap-1">
                          <button
                            type="button"
                            onClick={() =>
                              updateOverlay(selectedOverlay.id, { start_seconds: 0, end_seconds: 3 })
                            }
                            className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[9px] text-amber-300 hover:bg-amber-500/25"
                          >
                            Hook 0–3s
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              updateOverlay(selectedOverlay.id, { start_seconds: null, end_seconds: null })
                            }
                            className="rounded bg-zinc-800 px-1.5 py-0.5 text-[9px] text-zinc-300 hover:bg-zinc-700"
                          >
                            Suốt video
                          </button>
                        </div>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <input
                          type="number"
                          min={0}
                          max={3600}
                          step={0.5}
                          placeholder="Từ (s)"
                          value={selectedOverlay.start_seconds ?? ""}
                          onChange={(e) =>
                            updateOverlay(selectedOverlay.id, {
                              start_seconds: e.target.value === "" ? null : Math.max(0, Number(e.target.value)),
                            })
                          }
                          className="w-full rounded border border-zinc-800 bg-zinc-900 px-2 py-1 font-mono text-[11px] text-white"
                        />
                        <input
                          type="number"
                          min={0}
                          max={3600}
                          step={0.5}
                          placeholder="Đến (s)"
                          value={selectedOverlay.end_seconds ?? ""}
                          onChange={(e) =>
                            updateOverlay(selectedOverlay.id, {
                              end_seconds: e.target.value === "" ? null : Math.max(0, Number(e.target.value)),
                            })
                          }
                          className="w-full rounded border border-zinc-800 bg-zinc-900 px-2 py-1 font-mono text-[11px] text-white"
                        />
                      </div>
                    </div>

                    {selectedOverlay.kind === "text" ? (
                      <>
                        <textarea
                          rows={3}
                          value={selectedOverlay.text ?? ""}
                          onChange={(e) =>
                            updateOverlay(selectedOverlay.id, { text: e.target.value })
                          }
                          placeholder="Nhập chữ (nhấn Enter để xuống dòng)..."
                          className="w-full rounded-lg border border-zinc-700 bg-zinc-950 p-2 text-xs text-white focus:border-indigo-500 focus:outline-none"
                        />

                        {/* Font & Style Toggles (Bold / Italic / Uppercase / Shadow) */}
                        <div className="space-y-1.5">
                          <select
                            value={selectedOverlay.font_name}
                            onChange={(e) =>
                              updateOverlay(selectedOverlay.id, { font_name: e.target.value })
                            }
                            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-[11px] text-white"
                          >
                            {FONT_OPTIONS.map((f) => (
                              <option key={f.value} value={f.value}>
                                {f.label}
                              </option>
                            ))}
                          </select>
                          <div className="grid grid-cols-4 gap-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                updateOverlay(selectedOverlay.id, { bold: !selectedOverlay.bold })
                              }
                              className={`inline-flex items-center justify-center gap-1 rounded-lg border py-1 text-[11px] font-bold ${
                                selectedOverlay.bold
                                  ? "border-indigo-500 bg-indigo-500/25 text-white"
                                  : "border-zinc-800 bg-zinc-950 text-zinc-400"
                              }`}
                            >
                              <Bold className="h-3 w-3" /> Đậm
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                updateOverlay(selectedOverlay.id, {
                                  italic: !selectedOverlay.italic,
                                })
                              }
                              className={`inline-flex items-center justify-center gap-1 rounded-lg border py-1 text-[11px] italic ${
                                selectedOverlay.italic
                                  ? "border-indigo-500 bg-indigo-500/25 text-white"
                                  : "border-zinc-800 bg-zinc-950 text-zinc-400"
                              }`}
                            >
                              <Italic className="h-3 w-3" /> Nghiêng
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                updateOverlay(selectedOverlay.id, {
                                  uppercase: !selectedOverlay.uppercase,
                                })
                              }
                              className={`rounded-lg border py-1 text-[11px] font-semibold ${
                                selectedOverlay.uppercase
                                  ? "border-indigo-500 bg-indigo-500/25 text-white"
                                  : "border-zinc-800 bg-zinc-950 text-zinc-400"
                              }`}
                            >
                              AA Hoa
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                updateOverlay(selectedOverlay.id, {
                                  shadow_enabled: !selectedOverlay.shadow_enabled,
                                })
                              }
                              className={`rounded-lg border py-1 text-[11px] ${
                                selectedOverlay.shadow_enabled
                                  ? "border-indigo-500 bg-indigo-500/25 text-white"
                                  : "border-zinc-800 bg-zinc-950 text-zinc-400"
                              }`}
                            >
                              Bóng đổ
                            </button>
                          </div>
                        </div>

                        <div className="space-y-1">
                          <div className="flex justify-between text-[11px]">
                            <span className="text-zinc-400">Cỡ chữ (kéo 4 góc trên Canvas)</span>
                            <span className="font-mono text-white">{selectedOverlay.font_size}px</span>
                          </div>
                          <input
                            type="range"
                            min={14}
                            max={180}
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

                        <div className="grid grid-cols-2 gap-2">
                          <div className="space-y-1">
                            <div className="flex justify-between text-[10px]">
                              <span className="text-zinc-400">Độ dày viền chữ</span>
                              <span className="font-mono text-white">
                                {selectedOverlay.stroke_width}px
                              </span>
                            </div>
                            <input
                              type="range"
                              min={0}
                              max={28}
                              step={1}
                              value={selectedOverlay.stroke_width}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  stroke_width: Number(e.target.value),
                                })
                              }
                              className="w-full accent-indigo-500"
                            />
                          </div>
                          <div className="space-y-1">
                            <div className="flex justify-between text-[10px]">
                              <span className="text-zinc-400">Giãn dòng</span>
                              <span className="font-mono text-white">
                                {(selectedOverlay.line_height ?? 1.18).toFixed(2)}
                              </span>
                            </div>
                            <input
                              type="range"
                              min={0.9}
                              max={1.8}
                              step={0.05}
                              value={selectedOverlay.line_height ?? 1.18}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  line_height: Number(e.target.value),
                                })
                              }
                              className="w-full accent-indigo-500"
                            />
                          </div>
                        </div>

                        <div className="grid grid-cols-4 gap-2">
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
                            <label className="text-[10px] text-zinc-400">Màu viền</label>
                            <input
                              type="color"
                              value={selectedOverlay.stroke_color ?? "#000000"}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, { stroke_color: e.target.value })
                              }
                              className="mt-1 h-7 w-full cursor-pointer rounded border border-zinc-700 bg-zinc-950"
                            />
                          </div>
                          <div>
                            <label className="text-[10px] text-zinc-400">Nền hộp</label>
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
                            <label className="text-[10px] text-zinc-400">
                              Đậm nền ({Math.round(selectedOverlay.bg_opacity * 100)}%)
                            </label>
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

                        <div className="space-y-1">
                          <div className="flex items-center justify-between text-[10px]">
                            <span className="text-zinc-400">Độ rộng tối đa hộp chữ</span>
                            <span className="font-mono text-white">
                              {Math.round(selectedOverlay.max_width_percent)}%
                            </span>
                          </div>
                          <input
                            type="range"
                            min={15}
                            max={100}
                            step={1}
                            value={selectedOverlay.max_width_percent}
                            onChange={(e) =>
                              updateOverlay(selectedOverlay.id, {
                                max_width_percent: Number(e.target.value),
                              })
                            }
                            className="w-full accent-indigo-500"
                          />
                        </div>
                      </>
                    ) : (
                      <div className="space-y-2.5">
                        {/* Image Source Mode */}
                        <div className="space-y-1">
                          <label className="text-[10px] font-medium text-zinc-400">
                            Nguồn ảnh cho lớp này
                          </label>
                          <div className="grid grid-cols-3 gap-1">
                            {(
                              [
                                { id: "icon", label: "Ảnh tĩnh" },
                                { id: "video_frame", label: "Frame Video" },
                                { id: "story_cover", label: "Bìa truyện" },
                              ] as { id: OverlayImageSource; label: string }[]
                            ).map((srcOpt) => {
                              const curSrc = selectedOverlay.image_source ?? "icon";
                              return (
                                <button
                                  key={srcOpt.id}
                                  type="button"
                                  onClick={() =>
                                    updateOverlay(selectedOverlay.id, { image_source: srcOpt.id })
                                  }
                                  className={`rounded-lg border py-1 text-[10px] font-medium ${
                                    curSrc === srcOpt.id
                                      ? "border-amber-500 bg-amber-500/20 text-amber-200"
                                      : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-white"
                                  }`}
                                >
                                  {srcOpt.label}
                                </button>
                              );
                            })}
                          </div>
                        </div>

                        {(selectedOverlay.image_source ?? "icon") === "video_frame" && (
                          <div className="space-y-1">
                            <div className="flex justify-between text-[11px]">
                              <span className="text-zinc-400">Mốc cắt frame từ Video</span>
                              <span className="font-mono text-amber-300">
                                {Math.round(selectedOverlay.frame_time_percent ?? 5)}% thời lượng
                              </span>
                            </div>
                            <input
                              type="range"
                              min={0}
                              max={100}
                              step={1}
                              value={selectedOverlay.frame_time_percent ?? 5}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  frame_time_percent: Number(e.target.value),
                                })
                              }
                              className="w-full accent-amber-500"
                            />
                          </div>
                        )}

                        {(selectedOverlay.image_source ?? "icon") === "story_cover" && (
                          <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 px-2 py-1.5 text-[10px] text-amber-200/90">
                            Khi chạy <b>Auto Pipeline (Option 2)</b> sẽ tự lấy ảnh bìa truyện vừa cào. Nếu chạy Batch thường sẽ tự dự phòng bằng ảnh tĩnh đã chọn (hoặc Frame Video).
                          </div>
                        )}

                        {((selectedOverlay.image_source ?? "icon") === "icon" ||
                          (selectedOverlay.image_source ?? "icon") === "story_cover") &&
                          icons.length > 0 && (
                            <div className="space-y-1">
                              <label className="text-[10px] text-zinc-400">
                                {(selectedOverlay.image_source ?? "icon") === "icon"
                                  ? "Chọn ảnh từ Kho ảnh"
                                  : "Ảnh dự phòng (tùy chọn)"}
                              </label>
                              <div className="grid grid-cols-5 gap-1.5">
                                {icons.map((ico) => (
                                  <button
                                    key={ico.id}
                                    type="button"
                                    onClick={() =>
                                      updateOverlay(selectedOverlay.id, { icon_id: ico.id })
                                    }
                                    title={ico.name}
                                    className={`aspect-square overflow-hidden rounded border bg-zinc-900 p-0.5 ${
                                      selectedOverlay.icon_id === ico.id
                                        ? "border-amber-400 ring-1 ring-amber-400"
                                        : "border-zinc-800 hover:border-zinc-600"
                                    }`}
                                  >
                                    <img
                                      src={`${backendUrl}${ico.image_url}`}
                                      alt={ico.name}
                                      className="h-full w-full object-cover"
                                    />
                                  </button>
                                ))}
                              </div>
                            </div>
                          )}

                        {/* Quick Snap & Full Width Buttons */}
                        <div className="grid grid-cols-3 gap-1">
                          <button
                            type="button"
                            onClick={() =>
                              updateOverlay(selectedOverlay.id, {
                                width_percent: 100,
                                x_percent: 50,
                                fit_mode: "cover",
                              })
                            }
                            className="rounded border border-zinc-700 bg-zinc-900 py-1 text-[10px] text-zinc-200 hover:border-amber-500"
                          >
                            Full ngang 100%
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              const h = selectedOverlay.height_percent ?? 13;
                              updateOverlay(selectedOverlay.id, {
                                width_percent: 100,
                                height_percent: h,
                                x_percent: 50,
                                y_percent: h / 2,
                                fit_mode: "cover",
                              });
                            }}
                            className="rounded border border-zinc-700 bg-zinc-900 py-1 text-[10px] text-zinc-200 hover:border-amber-500"
                          >
                            Sát mép Trên
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              const h = selectedOverlay.height_percent ?? 25;
                              updateOverlay(selectedOverlay.id, {
                                width_percent: 100,
                                height_percent: h,
                                x_percent: 50,
                                y_percent: 100 - h / 2,
                                fit_mode: "cover",
                              });
                            }}
                            className="rounded border border-zinc-700 bg-zinc-900 py-1 text-[10px] text-zinc-200 hover:border-amber-500"
                          >
                            Sát mép Dưới
                          </button>
                        </div>

                        {/* Fit Mode */}
                        <div className="space-y-1">
                          <label className="text-[10px] text-zinc-400">Chế độ cắt ảnh vào khung</label>
                          <div className="grid grid-cols-3 gap-1">
                            {(
                              [
                                { id: "cover", label: "Phủ kín (Cover)" },
                                { id: "contain", label: "Tỷ lệ gốc" },
                                { id: "stretch", label: "Kéo giãn" },
                              ] as { id: ImageFitMode; label: string }[]
                            ).map((fm) => (
                              <button
                                key={fm.id}
                                type="button"
                                onClick={() =>
                                  updateOverlay(selectedOverlay.id, { fit_mode: fm.id })
                                }
                                className={`rounded-lg border py-1 text-[10px] ${
                                  (selectedOverlay.fit_mode ?? "contain") === fm.id
                                    ? "border-amber-500 bg-amber-500/20 text-white"
                                    : "border-zinc-800 bg-zinc-950 text-zinc-400"
                                }`}
                              >
                                {fm.label}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="grid grid-cols-2 gap-2">
                          <div className="space-y-1">
                            <div className="flex justify-between text-[10px]">
                              <span className="text-zinc-400">Rộng (%)</span>
                              <span className="font-mono text-white">
                                {Math.round(selectedOverlay.width_percent)}%
                              </span>
                            </div>
                            <input
                              type="range"
                              min={4}
                              max={100}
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
                            <div className="flex justify-between text-[10px]">
                              <span className="text-zinc-400">Cao (%)</span>
                              <span className="font-mono text-white">
                                {selectedOverlay.height_percent != null
                                  ? `${Math.round(selectedOverlay.height_percent)}%`
                                  : "Tự động"}
                              </span>
                            </div>
                            <input
                              type="range"
                              min={4}
                              max={100}
                              step={1}
                              value={
                                selectedOverlay.height_percent ??
                                Math.round(selectedOverlay.width_percent * 0.56)
                              }
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  height_percent: Number(e.target.value),
                                })
                              }
                              className="w-full accent-amber-500"
                            />
                          </div>
                        </div>

                        {(selectedOverlay.fit_mode ?? "contain") === "cover" &&
                          selectedOverlay.height_percent != null && (
                            <div className="grid grid-cols-2 gap-2">
                              <div className="space-y-0.5">
                                <div className="flex justify-between text-[10px]">
                                  <span className="text-zinc-400">Lấy vùng dọc (Crop Y)</span>
                                  <span className="font-mono text-white">
                                    {Math.round(selectedOverlay.crop_y_percent ?? 50)}%
                                  </span>
                                </div>
                                <input
                                  type="range"
                                  min={0}
                                  max={100}
                                  step={1}
                                  value={selectedOverlay.crop_y_percent ?? 50}
                                  onChange={(e) =>
                                    updateOverlay(selectedOverlay.id, {
                                      crop_y_percent: Number(e.target.value),
                                    })
                                  }
                                  className="w-full accent-amber-500"
                                />
                              </div>
                              <div className="space-y-0.5">
                                <div className="flex justify-between text-[10px]">
                                  <span className="text-zinc-400">Lấy vùng ngang (Crop X)</span>
                                  <span className="font-mono text-white">
                                    {Math.round(selectedOverlay.crop_x_percent ?? 50)}%
                                  </span>
                                </div>
                                <input
                                  type="range"
                                  min={0}
                                  max={100}
                                  step={1}
                                  value={selectedOverlay.crop_x_percent ?? 50}
                                  onChange={(e) =>
                                    updateOverlay(selectedOverlay.id, {
                                      crop_x_percent: Number(e.target.value),
                                    })
                                  }
                                  className="w-full accent-amber-500"
                                />
                              </div>
                            </div>
                          )}

                        <div className="grid grid-cols-2 gap-2">
                          <div className="space-y-0.5">
                            <div className="flex justify-between text-[10px]">
                              <span className="text-zinc-400">Độ rõ (Opacity)</span>
                              <span className="font-mono text-white">
                                {Math.round(selectedOverlay.opacity * 100)}%
                              </span>
                            </div>
                            <input
                              type="range"
                              min={0.1}
                              max={1}
                              step={0.05}
                              value={selectedOverlay.opacity}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  opacity: Number(e.target.value),
                                })
                              }
                              className="w-full accent-amber-500"
                            />
                          </div>
                          <div className="space-y-0.5">
                            <div className="flex justify-between text-[10px]">
                              <span className="text-zinc-400">Bo góc</span>
                              <span className="font-mono text-white">
                                {selectedOverlay.border_radius}px
                              </span>
                            </div>
                            <input
                              type="range"
                              min={0}
                              max={60}
                              step={2}
                              value={selectedOverlay.border_radius}
                              onChange={(e) =>
                                updateOverlay(selectedOverlay.id, {
                                  border_radius: Number(e.target.value),
                                })
                              }
                              className="w-full accent-amber-500"
                            />
                          </div>
                        </div>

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
                    )}
                  </div>
                )}

                {/* Upload & Image / Icon Library */}
                <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-950 p-3">
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-zinc-300">
                    <ImageIcon className="h-3.5 w-3.5 text-amber-400" />
                    Kho Ảnh Banner & Icon (PNG/JPG)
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
