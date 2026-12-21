import { getGmt7Hour } from "../../shared/utils/datetime";
import type { AutoPostTokenGroup } from "./types";

function normalizeShiftText(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/gi, "d")
    .toLowerCase()
    .trim();
}

export function resolveReferenceDate(scheduledLocal?: string | null): Date {
  const raw = (scheduledLocal || "").trim();
  if (raw) {
    const parsed = new Date(raw);
    if (!Number.isNaN(parsed.getTime())) {
      return parsed;
    }
  }
  return new Date();
}

function getShiftKeywordsForHour(hour: number): {
  label: string;
  keywordGroups: string[][];
} {
  if (hour >= 5 && hour < 12) {
    return {
      label: "Ca Sáng (05:00–11:59)",
      keywordGroups: [["sang", "morning", "am"]],
    };
  }
  if (hour >= 12 && hour < 18) {
    return {
      label: "Ca Chiều (12:00–17:59)",
      keywordGroups: [["chieu", "trua", "afternoon", "pm"]],
    };
  }
  if (hour >= 18 && hour < 22) {
    return {
      label: "Ca Tối / Đêm (18:00–21:59)",
      keywordGroups: [
        ["toi", "evening"],
        ["dem", "night", "khuya"],
      ],
    };
  }
  return {
    label: "Ca Đêm (22:00–04:59)",
    keywordGroups: [
      ["dem", "night", "khuya"],
      ["toi", "evening"],
    ],
  };
}

export function describeShiftTimePeriod(scheduledLocal?: string | null): string {
  const ref = resolveReferenceDate(scheduledLocal);
  return getShiftKeywordsForHour(getGmt7Hour(ref)).label;
}

/**
 * Pick the default token group matching the target hour in GMT+7 (either scheduled time
 * or current GMT+7 clock time). Users can override the selection anytime.
 */
export function pickTokenGroupForTime(
  tokenGroups: AutoPostTokenGroup[],
  scheduledLocal?: string | null,
): AutoPostTokenGroup | null {
  if (tokenGroups.length === 0) return null;

  const ref = resolveReferenceDate(scheduledLocal);
  const { keywordGroups } = getShiftKeywordsForHour(getGmt7Hour(ref));

  for (const keywords of keywordGroups) {
    const matches = tokenGroups.filter((tg) => {
      const normalized = normalizeShiftText(tg.name);
      return keywords.some((kw) => normalized.includes(kw));
    });
    if (matches.length > 0) {
      return matches.find((tg) => tg.active_token_count > 0) ?? matches[0];
    }
  }

  return tokenGroups.find((tg) => tg.active_token_count > 0) ?? tokenGroups[0];
}
