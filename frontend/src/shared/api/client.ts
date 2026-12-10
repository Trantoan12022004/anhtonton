export const DEFAULT_BACKEND_URL = "http://127.0.0.1:8766";

export async function getBackendBaseUrl(): Promise<string> {
  if (window.desktopApi) {
    const info = await window.desktopApi.getAppInfo();
    return info.backendUrl;
  }
  return DEFAULT_BACKEND_URL;
}

async function request<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const baseUrl = await getBackendBaseUrl();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${baseUrl}/api/v1${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (!response.ok) {
    let message = response.statusText;
    let errorCode: string | undefined;
    const raw = await response.text().catch(() => "");
    if (raw) {
      try {
        const parsed = JSON.parse(raw) as {
          detail?:
            | string
            | { message?: string; code?: string }
            | Array<{ msg?: string }>;
        };
        if (typeof parsed.detail === "string") {
          message = parsed.detail;
        } else if (
          parsed.detail &&
          !Array.isArray(parsed.detail) &&
          typeof parsed.detail === "object"
        ) {
          message = parsed.detail.message || raw;
          errorCode = parsed.detail.code;
        } else if (Array.isArray(parsed.detail) && parsed.detail[0]?.msg) {
          message = parsed.detail.map((item) => item.msg).filter(Boolean).join("; ");
        } else {
          message = raw;
        }
      } catch {
        message = raw;
      }
    }
    const err = new Error(message || `API ${response.status}`) as Error & { code?: string };
    if (errorCode) {
      err.code = errorCode;
    }
    throw err;
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>("GET", path);
}

export function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("POST", path, body);
}

export function apiPut<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("PUT", path, body);
}

export function apiPatch<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("PATCH", path, body);
}

export function apiDelete(path: string): Promise<void> {
  return request<void>("DELETE", path);
}
