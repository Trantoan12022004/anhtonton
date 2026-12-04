import { apiGet, apiPatch, apiPost } from "../../shared/api/client";
import type {
  DriveCandidate,
  SyncActionResult,
  SyncConfigUpdatePayload,
  SyncStatus,
} from "./types";

export function detectDriveDirs(): Promise<DriveCandidate[]> {
  return apiGet<DriveCandidate[]>("/sync/detect-drive");
}

export function fetchSyncStatus(): Promise<SyncStatus> {
  return apiGet<SyncStatus>("/sync/status");
}

export function updateSyncConfig(payload: SyncConfigUpdatePayload): Promise<SyncActionResult> {
  return apiPatch<SyncActionResult>("/sync/config", payload);
}

export function saveSyncToDrive(): Promise<SyncActionResult> {
  return apiPost<SyncActionResult>("/sync/save");
}

export function loadSyncFromDrive(): Promise<SyncActionResult> {
  return apiPost<SyncActionResult>("/sync/load");
}

export function triggerAutoSync(): Promise<SyncActionResult> {
  return apiPost<SyncActionResult>("/sync/auto-sync");
}

export function restoreSyncBackup(): Promise<SyncActionResult> {
  return apiPost<SyncActionResult>("/sync/restore-backup");
}
