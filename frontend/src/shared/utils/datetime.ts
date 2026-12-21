export const GMT7_TIMEZONE = "Asia/Ho_Chi_Minh";

const HAS_TZ_SUFFIX_RE = /(Z|[+-]\d{2}:?\d{2})$/i;

/**
 * Parse an ISO datetime string from backend (SQLite/FastAPI) as UTC when no timezone
 * suffix is present, preventing accidental 7-hour local-time drift.
 */
export function parseUtcIsoDate(iso: string | null | undefined): Date | null {
  const raw = (iso ?? "").trim();
  if (!raw) return null;
  const normalized = raw.includes("T") ? raw : raw.replace(" ", "T");
  const withTz = HAS_TZ_SUFFIX_RE.test(normalized) ? normalized : `${normalized}Z`;
  const dt = new Date(withTz);
  return Number.isNaN(dt.getTime()) ? null : dt;
}

/**
 * Format an ISO timestamp strictly in GMT+7 (Asia/Ho_Chi_Minh).
 */
export function formatGmt7DateTime(
  iso: string | null | undefined,
  includeSeconds = true,
): string {
  if (!iso) return "—";
  const dt = parseUtcIsoDate(iso);
  if (!dt) return iso;
  return dt.toLocaleString("vi-VN", {
    timeZone: GMT7_TIMEZONE,
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    ...(includeSeconds ? { second: "2-digit" } : {}),
  });
}

/**
 * Format a YYYY-MM-DD calendar date (already in GMT+7) as DD/MM/YYYY.
 */
export function formatGmt7DateLabel(yyyyMmDd: string | null | undefined): string {
  const raw = (yyyyMmDd ?? "").trim();
  if (!raw) return "—";
  const parts = raw.slice(0, 10).split("-");
  if (parts.length !== 3) return raw;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

/**
 * Return current hour (0..23) in GMT+7 (Asia/Ho_Chi_Minh).
 */
export function getGmt7Hour(ref: Date = new Date()): number {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: GMT7_TIMEZONE,
    hour: "2-digit",
    hourCycle: "h23",
  }).formatToParts(ref);
  const hourStr = parts.find((p) => p.type === "hour")?.value;
  const parsed = hourStr ? Number(hourStr) : NaN;
  return Number.isNaN(parsed) ? ref.getHours() : parsed;
}

/**
 * Convert an HTML datetime-local value (e.g. "2026-12-21T20:30") interpreting it
 * strictly in GMT+7 (+07:00) into an ISO-8601 UTC string for backend storage.
 */
export function parseGmt7LocalInputToIso(localInput: string | null | undefined): string | null {
  const raw = (localInput ?? "").trim();
  if (!raw) return null;
  const withTz = HAS_TZ_SUFFIX_RE.test(raw) ? raw : `${raw}:00+07:00`.replace(/(:00){2}\+07:00$/, ":00+07:00");
  const normalized =
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(raw) ? `${raw}:00+07:00` : withTz;
  const dt = new Date(normalized);
  return Number.isNaN(dt.getTime()) ? null : dt.toISOString();
}
