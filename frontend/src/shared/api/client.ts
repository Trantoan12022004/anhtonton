const DEFAULT_BACKEND_URL = "http://127.0.0.1:8765";

export async function getBackendBaseUrl(): Promise<string> {
  if (window.desktopApi) {
    const info = await window.desktopApi.getAppInfo();
    return info.backendUrl;
  }
  return DEFAULT_BACKEND_URL;
}

export async function apiGet<T>(path: string): Promise<T> {
  const baseUrl = await getBackendBaseUrl();
  const response = await fetch(`${baseUrl}/api/v1${path}`, {
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`API ${response.status}: ${detail || response.statusText}`);
  }

  return (await response.json()) as T;
}
