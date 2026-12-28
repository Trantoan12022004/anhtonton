import { apiDelete, apiGet, apiPatch, apiPost, apiPut, getBackendBaseUrl } from "../../../../shared/api/client";
import type {
  ActiveStudioJob,
  AiVideoSettings,
  AiVideoSettingsUpdate,
  AutoPipelineItem,
  AutoPipelineJob,
  BatchRenderJob,
  CapcutScanResult,
  ColorFilterItem,
  CommentScanResult,
  DopieEstimate,
  DopieMuse2Config,
  DopieStatus,
  IconAssetItem,
  OutroAssetItem,
  PresetTestRenderResult,
  RealesrganInstallResult,
  StudioPresetItem,
  StudioPresetPayload,
  StudioSettings,
  TestRenderJobStatus,
  TtdSessionStatus,
} from "./types";

export function fetchStudioSettings(): Promise<StudioSettings> {
  return apiGet<StudioSettings>("/studio/settings");
}

export function updateStudioSettings(capcutCacheDir: string): Promise<StudioSettings> {
  return apiPatch<StudioSettings>("/studio/settings", { capcut_cache_dir: capcutCacheDir });
}

export function installRealesrganTool(): Promise<RealesrganInstallResult> {
  return apiPost<RealesrganInstallResult>("/studio/tools/install-realesrgan");
}

export function fetchColorFilters(params?: {
  sourceType?: string;
  search?: string;
}): Promise<ColorFilterItem[]> {
  const q = new URLSearchParams();
  if (params?.sourceType && params.sourceType !== "all") q.set("source_type", params.sourceType);
  if (params?.search?.trim()) q.set("search", params.search.trim());
  const qs = q.toString();
  return apiGet<ColorFilterItem[]>(`/studio/filters${qs ? `?${qs}` : ""}`);
}

export function scanCapcutCachedFilters(capcutCacheDir?: string): Promise<CapcutScanResult> {
  const qs = capcutCacheDir?.trim()
    ? `?capcut_cache_dir=${encodeURIComponent(capcutCacheDir.trim())}`
    : "";
  return apiPost<CapcutScanResult>(`/studio/filters/scan-capcut${qs}`);
}

export async function importCustomFilter(params: {
  name: string;
  category?: string;
  lutFile: File;
  coverFile?: File | null;
}): Promise<ColorFilterItem> {
  const baseUrl = await getBackendBaseUrl();
  const form = new FormData();
  form.append("name", params.name);
  if (params.category?.trim()) form.append("category", params.category.trim());
  form.append("lut_file", params.lutFile);
  if (params.coverFile) form.append("cover_file", params.coverFile);

  const resp = await fetch(`${baseUrl}/api/v1/studio/filters/import`, {
    method: "POST",
    body: form,
  });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const parsed = (await resp.json()) as { detail?: string };
      if (parsed.detail) detail = parsed.detail;
    } catch {
      // ignore
    }
    throw new Error(detail || `Import failed (${resp.status})`);
  }
  return (await resp.json()) as ColorFilterItem;
}

export function deleteColorFilter(filterId: number): Promise<void> {
  return apiDelete(`/studio/filters/${filterId}`);
}

// --- Icon Library ---

export function fetchStudioIcons(): Promise<IconAssetItem[]> {
  return apiGet<IconAssetItem[]>("/studio/icons");
}

export async function uploadStudioIcon(params: {
  name: string;
  file: File;
  removeBg: boolean;
}): Promise<IconAssetItem> {
  const baseUrl = await getBackendBaseUrl();
  const form = new FormData();
  form.append("name", params.name);
  form.append("remove_bg", params.removeBg ? "true" : "false");
  form.append("file", params.file);

  const resp = await fetch(`${baseUrl}/api/v1/studio/icons`, {
    method: "POST",
    body: form,
  });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const parsed = (await resp.json()) as { detail?: string };
      if (parsed.detail) detail = parsed.detail;
    } catch {
      // ignore
    }
    throw new Error(detail || `Upload icon failed (${resp.status})`);
  }
  return (await resp.json()) as IconAssetItem;
}

export function deleteStudioIcon(iconId: number): Promise<void> {
  return apiDelete(`/studio/icons/${iconId}`);
}

// --- Video Outro Library ---

export function fetchStudioOutros(): Promise<OutroAssetItem[]> {
  return apiGet<OutroAssetItem[]>("/studio/outros");
}

export async function uploadStudioOutro(params: {
  name: string;
  file: File;
}): Promise<OutroAssetItem> {
  const baseUrl = await getBackendBaseUrl();
  const form = new FormData();
  form.append("name", params.name);
  form.append("file", params.file);

  const resp = await fetch(`${baseUrl}/api/v1/studio/outros`, {
    method: "POST",
    body: form,
  });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const parsed = (await resp.json()) as {
        detail?: string | Array<{ msg?: string }> | Record<string, unknown>;
      };
      if (typeof parsed.detail === "string" && parsed.detail.trim()) {
        detail = parsed.detail;
      } else if (Array.isArray(parsed.detail)) {
        const msgs = parsed.detail
          .map((item) => (typeof item?.msg === "string" ? item.msg : ""))
          .filter(Boolean);
        if (msgs.length > 0) detail = msgs.join("; ");
      } else if (parsed.detail && typeof parsed.detail === "object") {
        detail = JSON.stringify(parsed.detail);
      }
    } catch {
      try {
        const rawText = await resp.text();
        if (rawText.trim()) detail = rawText.slice(0, 300);
      } catch {
        // ignore
      }
    }
    throw new Error(detail || `Upload outro failed (${resp.status})`);
  }
  return (await resp.json()) as OutroAssetItem;
}

export function importStudioOutroFromPath(params: {
  name?: string;
  filePath: string;
}): Promise<OutroAssetItem> {
  return apiPost<OutroAssetItem>("/studio/outros/from-path", {
    name: params.name?.trim() || "",
    file_path: params.filePath,
  });
}

export function deleteStudioOutro(outroId: number): Promise<void> {
  return apiDelete(`/studio/outros/${outroId}`);
}

// --- Studio Presets ---

export function fetchStudioPresets(): Promise<StudioPresetItem[]> {
  return apiGet<StudioPresetItem[]>("/studio/presets");
}

export function createStudioPreset(payload: StudioPresetPayload): Promise<StudioPresetItem> {
  return apiPost<StudioPresetItem>("/studio/presets", payload);
}

export function updateStudioPreset(
  presetId: number,
  payload: Partial<StudioPresetPayload>,
): Promise<StudioPresetItem> {
  return apiPatch<StudioPresetItem>(`/studio/presets/${presetId}`, payload);
}

export function duplicateStudioPreset(presetId: number): Promise<StudioPresetItem> {
  return apiPost<StudioPresetItem>(`/studio/presets/${presetId}/duplicate`);
}

export function deleteStudioPreset(presetId: number): Promise<void> {
  return apiDelete(`/studio/presets/${presetId}`);
}

export function testRenderStudioPreset(
  presetId: number,
  videoPath: string,
  maxDurationSeconds?: number,
): Promise<PresetTestRenderResult> {
  return apiPost<PresetTestRenderResult>(`/studio/presets/${presetId}/test-render`, {
    video_path: videoPath,
    max_duration_seconds: maxDurationSeconds ?? null,
  });
}

export function startPresetTestRenderJob(
  presetId: number,
  videoPath: string,
  maxDurationSeconds?: number,
): Promise<TestRenderJobStatus> {
  return apiPost<TestRenderJobStatus>(`/studio/presets/${presetId}/test-render-jobs`, {
    video_path: videoPath,
    max_duration_seconds: maxDurationSeconds ?? null,
  });
}

export function fetchTestRenderJobStatus(jobId: string): Promise<TestRenderJobStatus> {
  return apiGet<TestRenderJobStatus>(`/studio/test-render-jobs/${jobId}`);
}

// --- Option 1: Batch Preset Production ---

export function fetchBatchRenderJobs(limit = 20): Promise<BatchRenderJob[]> {
  return apiGet<BatchRenderJob[]>(`/studio/jobs/batch?limit=${limit}`);
}

export function fetchBatchRenderJobDetail(jobId: number): Promise<BatchRenderJob> {
  return apiGet<BatchRenderJob>(`/studio/jobs/batch/${jobId}`);
}

export function startBatchRenderJob(payload: {
  video_paths: string[];
  preset_ids: number[];
  max_concurrency?: number;
  project_id?: number | null;
}): Promise<BatchRenderJob> {
  return apiPost<BatchRenderJob>("/studio/jobs/batch", payload);
}

export function cancelBatchRenderJob(jobId: number): Promise<BatchRenderJob> {
  return apiPost<BatchRenderJob>(`/studio/jobs/batch/${jobId}/cancel`);
}

export function deleteBatchRenderJob(jobId: number): Promise<void> {
  return apiDelete(`/studio/jobs/batch/${jobId}`);
}

// --- Option 2: Full Automation Pipeline ---

export function fetchAutoPipelineJobs(limit = 20): Promise<AutoPipelineJob[]> {
  return apiGet<AutoPipelineJob[]>(`/studio/jobs/auto-pipeline?limit=${limit}`);
}

export function fetchAutoPipelineJobDetail(jobId: number): Promise<AutoPipelineJob> {
  return apiGet<AutoPipelineJob>(`/studio/jobs/auto-pipeline/${jobId}`);
}

export function startAutoPipelineJob(payload: {
  reels_urls: string[];
  preset_ids: number[];
  pipeline_mode?: "render_with_presets" | "caption_only_wait_video";
  pause_before_scrape: boolean;
  append_link_to_caption?: boolean;
  translate_to_en?: boolean | null;
  max_chapters?: number | null;
  max_concurrency?: number | null;
  project_id?: number | null;
  ai_video_enabled?: boolean;
  ai_pause_before_generate?: boolean;
  ai_video_config?: DopieMuse2Config | null;
}): Promise<AutoPipelineJob> {
  return apiPost<AutoPipelineJob>("/studio/jobs/auto-pipeline", payload);
}

export function pauseAutoPipelineJob(jobId: number): Promise<AutoPipelineJob> {
  return apiPost<AutoPipelineJob>(`/studio/jobs/auto-pipeline/${jobId}/pause`);
}

export function resumeAutoPipelineJob(
  jobId: number,
  payload?: {
    max_concurrency?: number | null;
    max_chapters?: number | null;
    retry_failed?: boolean;
  },
): Promise<AutoPipelineJob> {
  return apiPost<AutoPipelineJob>(`/studio/jobs/auto-pipeline/${jobId}/resume`, payload ?? {});
}

export function cancelAutoPipelineJob(jobId: number): Promise<AutoPipelineJob> {
  return apiPost<AutoPipelineJob>(`/studio/jobs/auto-pipeline/${jobId}/cancel`);
}

export async function downloadAutoPipelineExcel(jobId: number, fallbackFilename?: string): Promise<void> {
  const baseUrl = await getBackendBaseUrl();
  const resp = await fetch(`${baseUrl}/api/v1/studio/jobs/auto-pipeline/${jobId}/export-excel`, {
    method: "GET",
  });
  if (!resp.ok) {
    const raw = await resp.text().catch(() => "");
    throw new Error(raw || `Lỗi xuất Excel (${resp.status})`);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fallbackFilename || `auto_pipeline_${jobId}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function exportAutoPipelineBundle(
  jobId: number,
  payload: {
    target_dir: string;
    prefix_sequence?: boolean;
    excel_filename?: string | null;
  },
): Promise<{
  target_dir: string;
  excel_path: string;
  total_rows: number;
  exported_videos_count: number;
  skipped_no_video_count: number;
  missing_files: string[];
  message: string;
}> {
  return apiPost(`/studio/jobs/auto-pipeline/${jobId}/export-bundle`, payload);
}

export function resumeAutoPipelineItem(
  itemId: number,
  payload: {
    story_url?: string;
    first_chapter_url?: string;
    total_chapters?: number;
    story_title?: string;
    skip_scrape?: boolean;
    translate_to_en?: boolean | null;
    ai_prompt?: string;
    retry_rip_prompt?: boolean;
    retry_failed_variants_only?: boolean;
  },
): Promise<AutoPipelineItem> {
  return apiPost<AutoPipelineItem>(`/studio/jobs/auto-pipeline/items/${itemId}/resume`, payload);
}

export function deleteAutoPipelineJob(jobId: number): Promise<void> {
  return apiDelete(`/studio/jobs/auto-pipeline/${jobId}`);
}

export function fetchActiveStudioJob(): Promise<ActiveStudioJob> {
  return apiGet<ActiveStudioJob>("/studio/jobs/active");
}

export function scanAutoPipelineItemComments(itemId: number): Promise<CommentScanResult> {
  return apiPost<CommentScanResult>(`/studio/jobs/auto-pipeline/items/${itemId}/scan-comment`, {});
}

export function registerElectronBridge(url: string, token: string): Promise<void> {
  return apiPost<void>("/studio/internal/electron-bridge", { url, token });
}

// --- Option 2 Type 2 AI Video (TTD Ripper -> Dopie Muse 2) ---

export function fetchAiVideoSettings(): Promise<AiVideoSettings> {
  return apiGet<AiVideoSettings>("/studio/ai-video/settings");
}

export function updateAiVideoSettings(payload: AiVideoSettingsUpdate): Promise<AiVideoSettings> {
  return apiPut<AiVideoSettings>("/studio/ai-video/settings", payload);
}

export function fetchDopieStatus(refresh = false): Promise<DopieStatus> {
  return apiGet<DopieStatus>(`/studio/ai-video/dopie/status${refresh ? "?refresh=true" : ""}`);
}

export function estimateDopieCost(payload: {
  config: DopieMuse2Config;
  reels_count: number;
  sample_prompt?: string;
}): Promise<DopieEstimate> {
  return apiPost<DopieEstimate>("/studio/ai-video/dopie/estimate", payload);
}

export function fetchTtdSessionStatus(): Promise<TtdSessionStatus> {
  return apiGet<TtdSessionStatus>("/studio/ai-video/ttd/status");
}
