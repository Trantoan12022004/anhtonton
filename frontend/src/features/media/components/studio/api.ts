import { apiDelete, apiGet, apiPatch, apiPost, getBackendBaseUrl } from "../../../../shared/api/client";
import type { CapcutScanResult, ColorFilterItem, StudioSettings } from "./types";

export function fetchStudioSettings(): Promise<StudioSettings> {
  return apiGet<StudioSettings>("/studio/settings");
}

export function updateStudioSettings(capcutCacheDir: string): Promise<StudioSettings> {
  return apiPatch<StudioSettings>("/studio/settings", { capcut_cache_dir: capcutCacheDir });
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
