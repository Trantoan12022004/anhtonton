import { apiGet } from "../../shared/api/client";
import type { HealthResponse } from "./types";

export function fetchHealth(): Promise<HealthResponse> {
  return apiGet<HealthResponse>("/health");
}
