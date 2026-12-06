import { apiGet, apiPost } from "../../shared/api/client";
import type {
  LicensePlansResponse,
  LicenseRequestPayload,
  LicenseStatus,
} from "./types";

export function fetchLicenseStatus(force = false): Promise<LicenseStatus> {
  const qs = force ? "?force=true" : "";
  return apiGet<LicenseStatus>(`/license/status${qs}`);
}

export function fetchLicensePlans(): Promise<LicensePlansResponse> {
  return apiGet<LicensePlansResponse>("/license/plans");
}

export function submitLicenseRequest(
  payload: LicenseRequestPayload,
): Promise<LicenseStatus> {
  return apiPost<LicenseStatus>("/license/request", payload);
}
