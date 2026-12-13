import { apiGet, apiPatch, apiPost } from "../../shared/api/client";
import type {
  ClearCacheResponse,
  HealthResponse,
  StorageLocationUpdatePayload,
  StorageLocationUpdateResponse,
  SystemSettings,
  SystemSettingsUpdatePayload,
} from "./types";

export function fetchHealth(): Promise<HealthResponse> {
  return apiGet<HealthResponse>("/health");
}

export function fetchSystemSettings(): Promise<SystemSettings> {
  return apiGet<SystemSettings>("/system/settings");
}

export function updateSystemSettings(
  payload: SystemSettingsUpdatePayload,
): Promise<SystemSettings> {
  return apiPatch<SystemSettings>("/system/settings", payload);
}

export function clearSystemCache(): Promise<ClearCacheResponse> {
  return apiPost<ClearCacheResponse>("/system/clear-cache");
}

export function updateStorageLocation(
  payload: StorageLocationUpdatePayload,
): Promise<StorageLocationUpdateResponse> {
  return apiPost<StorageLocationUpdateResponse>("/system/storage-dir", payload);
}
