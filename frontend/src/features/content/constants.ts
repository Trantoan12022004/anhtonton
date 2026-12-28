import type { ContentOriginMode, ContentSourceStatus, ContentStatus } from "./types";

export const PROJECT_COLOR_PALETTE = [
  "#6366F1",
  "#10B981",
  "#F59E0B",
  "#EC4899",
  "#0EA5E9",
  "#8B5CF6",
  "#EF4444",
  "#14B8A6",
];

export const ITEM_STATUS_META: Record<
  ContentStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  ready: {
    label: "Sẵn sàng",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    dotClass: "bg-emerald-400",
  },
  queued: {
    label: "Đang chờ đăng",
    badgeClass: "border-violet-500/40 bg-violet-500/15 text-violet-300",
    dotClass: "bg-violet-400",
  },
  used: {
    label: "Đã dùng",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-300",
    dotClass: "bg-sky-400",
  },
  archived: {
    label: "Lưu trữ",
    badgeClass: "border-zinc-700 bg-zinc-800/80 text-zinc-400",
    dotClass: "bg-zinc-500",
  },
};

export const SOURCE_STATUS_META: Record<
  ContentSourceStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  waiting_video: {
    label: "Chưa có video",
    badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    dotClass: "bg-amber-400",
  },
  ready: {
    label: "Sẵn sàng",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    dotClass: "bg-emerald-400",
  },
  used: {
    label: "Đã dùng",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-300",
    dotClass: "bg-sky-400",
  },
  archived: {
    label: "Lưu trữ",
    badgeClass: "border-zinc-700 bg-zinc-800/80 text-zinc-400",
    dotClass: "bg-zinc-500",
  },
};

export const ORIGIN_META: Record<ContentOriginMode, { label: string; badgeClass: string }> = {
  option1_batch: {
    label: "Batch Preset",
    badgeClass: "border-fuchsia-500/35 bg-fuchsia-500/15 text-fuchsia-300",
  },
  option2_auto: {
    label: "Kiểu 1 · Auto Reels",
    badgeClass: "border-amber-500/35 bg-amber-500/15 text-amber-300",
  },
  type2_caption_only: {
    label: "Kiểu 2 · Chờ Video",
    badgeClass: "border-emerald-500/35 bg-emerald-500/15 text-emerald-300",
  },
  manual: {
    label: "Thủ công",
    badgeClass: "border-zinc-700 bg-zinc-800/70 text-zinc-300",
  },
};

export const CONTENT_PAGE_SIZE_OPTIONS = [24, 48, 100] as const;
