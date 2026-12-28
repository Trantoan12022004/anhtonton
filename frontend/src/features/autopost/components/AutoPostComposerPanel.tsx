import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  CheckSquare,
  Clapperboard,
  Clock,
  Eye,
  Film,
  Layers,
  Link2Off,
  Loader2,
  Lock,
  MessageSquareText,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Unlock,
  Zap,
} from "lucide-react";
import { parseGmt7LocalInputToIso } from "../../../shared/utils/datetime";
import { unlockPage, verifyUnlockPage } from "../../analytics/api";
import {
  CopyPageNameButton,
  ManualPostButton,
} from "../../analytics/components/ManualPostButton";
import { formatCompactNumber } from "../../analytics/components/StatusBadge";
import { fetchContentItems } from "../../content/api";
import {
  createAutoPostCampaign,
  fetchAutoPostSettings,
  fetchAutoPostTargets,
  previewAutoPostCampaign,
} from "../api";
import type { AutoPostPreviewResponse, CommentMode, TokenDistributionMode } from "../types";
import { TokenDistributionModePicker } from "./TokenDistributionModePicker";

interface AutoPostComposerPanelProps {
  onCampaignCreated: (campaignId: number) => void;
}

export function AutoPostComposerPanel({ onCampaignCreated }: AutoPostComposerPanelProps) {
  const queryClient = useQueryClient();

  const settingsQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
  });

  const [selectedPageIds, setSelectedPageIds] = useState<number[]>([]);
  const [selectedContentIds, setSelectedContentIds] = useState<number[]>([]);
  const [pageSearch, setPageSearch] = useState("");
  const [contentSearch, setContentSearch] = useState("");
  const [onlyEligiblePages, setOnlyEligiblePages] = useState(false);
  const [selectedTokenId, setSelectedTokenId] = useState<number | null>(null);
  const [minViewsFilter, setMinViewsFilter] = useState<number>(0);
  const [pageSortBy, setPageSortBy] = useState<
    "views_desc" | "delta_24h_desc" | "followers_desc" | "name_asc"
  >("views_desc");
  const [topPickCount, setTopPickCount] = useState("10");

  const [campaignName, setCampaignName] = useState("");
  const [commentEnabled, setCommentEnabled] = useState(true);
  const [commentPrefix, setCommentPrefix] = useState("FULL STORY");
  const [commentMode, setCommentMode] = useState<CommentMode>("after_all");
  const [isAiGenerated, setIsAiGenerated] = useState(true);
  const [stripLinkFromCaption, setStripLinkFromCaption] = useState(false);
  const [tokenDistributionMode, setTokenDistributionMode] =
    useState<TokenDistributionMode>("daily_single_token");
  const [cooldownHours, setCooldownHours] = useState("5");
  const [scheduledLocal, setScheduledLocal] = useState("");

  const [previewData, setPreviewData] = useState<AutoPostPreviewResponse | null>(null);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setCommentEnabled(s.default_comment_enabled);
    setCommentPrefix(s.default_comment_prefix || "FULL STORY");
    setCommentMode(s.default_comment_mode ?? "after_all");
    setIsAiGenerated(s.default_is_ai_generated ?? true);
    setStripLinkFromCaption(s.default_strip_link_from_caption ?? false);
    setTokenDistributionMode(
      s.token_distribution_mode === "daily_single_token" ? "daily_single_token" : "round_robin",
    );
    setCooldownHours(String(s.default_cooldown_hours));
  }, [settingsQuery.data]);

  const targetsQuery = useQuery({
    queryKey: ["autopost-targets", null, tokenDistributionMode],
    queryFn: () => fetchAutoPostTargets(null, tokenDistributionMode),
  });

  const contentQuery = useQuery({
    queryKey: ["autopost-unassigned-content", contentSearch],
    queryFn: () =>
      fetchContentItems({
        status: "ready,queued",
        unassigned_only: true,
        search: contentSearch || undefined,
        limit: 200,
      }),
  });

  const pages = targetsQuery.data?.pages ?? [];
  const pageGroups = targetsQuery.data?.page_groups ?? [];
  const tokenOptions = targetsQuery.data?.tokens ?? [];
  const activeTokenOption = useMemo(
    () => (selectedTokenId !== null ? tokenOptions.find((t) => t.id === selectedTokenId) ?? null : null),
    [tokenOptions, selectedTokenId],
  );
  const unassignedItems = contentQuery.data?.items ?? [];
  const readyContentItems = useMemo(
    () => unassignedItems.filter((ci) => ci.status === "ready"),
    [unassignedItems],
  );
  const queuedContentCount = useMemo(
    () => unassignedItems.filter((ci) => ci.status === "queued").length,
    [unassignedItems],
  );

  // Automatically remove any page or content that became locked in another campaign
  useEffect(() => {
    if (pages.length === 0) return;
    const lockedPageSet = new Set(pages.filter((p) => p.in_active_campaign).map((p) => p.id));
    if (lockedPageSet.size === 0) return;
    setSelectedPageIds((prev) => {
      const next = prev.filter((id) => !lockedPageSet.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [pages]);

  useEffect(() => {
    if (unassignedItems.length === 0) return;
    const readySet = new Set(readyContentItems.map((ci) => ci.id));
    setSelectedContentIds((prev) => {
      const next = prev.filter((id) => readySet.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [unassignedItems, readyContentItems]);

  const filteredPages = useMemo(() => {
    const q = pageSearch.trim().toLowerCase();
    const list = pages.filter((p) => {
      if (onlyEligiblePages && !p.eligible_for_post) return false;
      if (selectedTokenId !== null) {
        const linked = p.linked_token_ids ?? (p.primary_token_id ? [p.primary_token_id] : []);
        if (!linked.includes(selectedTokenId)) return false;
      }
      if (minViewsFilter > 0 && p.total_reel_views < minViewsFilter) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        p.fb_page_id.toLowerCase().includes(q) ||
        (p.page_group_name || "").toLowerCase().includes(q) ||
        (p.primary_token_name || "").toLowerCase().includes(q)
      );
    });
    return [...list].sort((a, b) => {
      switch (pageSortBy) {
        case "views_desc":
          return b.total_reel_views - a.total_reel_views || a.name.localeCompare(b.name, "vi");
        case "delta_24h_desc":
          return (
            (b.views_delta_24h ?? 0) - (a.views_delta_24h ?? 0) ||
            b.total_reel_views - a.total_reel_views
          );
        case "followers_desc":
          return (
            (b.followers_count ?? 0) - (a.followers_count ?? 0) ||
            b.total_reel_views - a.total_reel_views
          );
        case "name_asc":
        default:
          return a.name.localeCompare(b.name, "vi");
      }
    });
  }, [pages, pageSearch, onlyEligiblePages, selectedTokenId, minViewsFilter, pageSortBy]);

  const invalidateTargets = () => {
    void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics-pages"] });
  };

  const unlockMutation = useMutation({
    mutationFn: (pageId: number) => unlockPage(pageId),
    onSuccess: () => {
      setBanner({ tone: "ok", text: "Đã mở khóa nghỉ giãn cách cho Page." });
      invalidateTargets();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const verifyMutation = useMutation({
    mutationFn: (pageId: number) => verifyUnlockPage(pageId),
    onSuccess: (res) => {
      setBanner({ tone: res.unlocked ? "ok" : "error", text: res.message });
      invalidateTargets();
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const previewMutation = useMutation({
    mutationFn: () => {
      if (selectedPageIds.length === 0) throw new Error("Hãy chọn ít nhất 1 Fanpage đích.");
      return previewAutoPostCampaign({
        preferred_token_id: selectedTokenId,
        token_distribution_mode: tokenDistributionMode,
        page_ids: selectedPageIds,
        content_item_ids: selectedContentIds.length > 0 ? selectedContentIds : undefined,
        comment_enabled: commentEnabled,
        comment_prefix: commentPrefix.trim() || "FULL STORY",
        strip_link_from_caption: stripLinkFromCaption,
      });
    },
    onSuccess: (data) => {
      setPreviewData(data);
      setBanner(null);
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const launchMutation = useMutation({
    mutationFn: () => {
      const readyRows = (previewData?.rows ?? []).filter(
        (r) => r.ready && r.content_item_id !== null,
      );
      if (readyRows.length === 0) {
        throw new Error("Không có cặp Page - Video nào sẵn sàng để đăng.");
      }
      const scheduledIso = parseGmt7LocalInputToIso(scheduledLocal);
      return createAutoPostCampaign({
        name: campaignName.trim() || null,
        preferred_token_id: selectedTokenId,
        token_distribution_mode: tokenDistributionMode,
        pairs: readyRows.map((r) => ({
          page_id: r.page_id,
          content_item_id: r.content_item_id!,
        })),
        cooldown_hours: Math.max(0, Number(cooldownHours) || 0),
        comment_enabled: commentEnabled,
        comment_prefix: commentPrefix.trim() || "FULL STORY",
        comment_mode: commentMode,
        is_ai_generated: isAiGenerated,
        strip_link_from_caption: stripLinkFromCaption,
        scheduled_at: scheduledIso,
      });
    },
    onSuccess: (camp) => {
      setPreviewData(null);
      setSelectedPageIds([]);
      setSelectedContentIds([]);
      setCampaignName("");
      setScheduledLocal("");
      void queryClient.invalidateQueries({ queryKey: ["autopost-targets"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-unassigned-content"] });
      void queryClient.invalidateQueries({ queryKey: ["autopost-campaigns"] });
      void queryClient.invalidateQueries({ queryKey: ["content-items"] });
      onCampaignCreated(camp.id);
    },
    onError: (err: Error) => {
      setBanner({ tone: "error", text: err.message });
    },
  });

  const togglePage = (pid: number) => {
    const target = pages.find((p) => p.id === pid);
    if (target?.in_active_campaign) return;
    setPreviewData(null);
    setSelectedPageIds((prev) =>
      prev.includes(pid) ? prev.filter((id) => id !== pid) : [...prev, pid],
    );
  };

  const selectEligibleInPageGroup = (groupId: number) => {
    setPreviewData(null);
    const groupPageIds = pages
      .filter((p) => p.page_group_id === groupId && p.eligible_for_post && !p.in_active_campaign)
      .map((p) => p.id);
    setSelectedPageIds((prev) => Array.from(new Set([...prev, ...groupPageIds])));
  };

  const selectAllEligiblePages = () => {
    setPreviewData(null);
    setSelectedPageIds(
      filteredPages.filter((p) => p.eligible_for_post && !p.in_active_campaign).map((p) => p.id),
    );
  };

  const selectTopEligiblePages = (count: number) => {
    const n = Math.max(1, Math.floor(count || 1));
    setPreviewData(null);
    const eligible = filteredPages.filter((p) => p.eligible_for_post && !p.in_active_campaign);
    setSelectedPageIds(eligible.slice(0, n).map((p) => p.id));
  };

  const toggleContent = (cid: number) => {
    const target = unassignedItems.find((c) => c.id === cid);
    if (!target || target.status !== "ready") return;
    setPreviewData(null);
    setSelectedContentIds((prev) =>
      prev.includes(cid) ? prev.filter((id) => id !== cid) : [...prev, cid],
    );
  };

  const autoPickMatchingContent = () => {
    setPreviewData(null);
    const needed = Math.max(selectedPageIds.length, 1);
    setSelectedContentIds(readyContentItems.slice(0, needed).map((c) => c.id));
  };

  const readyPreviewCount = previewData?.ready_count ?? 0;

  return (
    <div className="space-y-5">
      {banner && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-2.5 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {banner.tone === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{banner.text}</span>
        </div>
      )}

      {/* Auto Failover & Sequential Queue Info */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-500/20 bg-indigo-500/5 px-4 py-2.5 text-xs text-zinc-300">
        <span className="inline-flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          Tự động dùng <strong className="text-emerald-300">Token Chính (#1)</strong> của từng Page; nếu lỗi/khóa sẽ tự chuyển sang <strong className="text-sky-300">Token Dự phòng (#2, #3)</strong>.
        </span>
        <span className="text-[11px] text-zinc-400">
          Nếu đang có chiến dịch chạy, chiến dịch mới sẽ tự động xếp vào hàng chờ.
        </span>
      </div>

      {/* Step 1 & Step 2 side-by-side */}
      <div className="grid gap-5 lg:grid-cols-2">
        {/* Step 1: Select Target Pages / Page Groups */}
        <div className="flex flex-col rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
              <Layers className="h-4 w-4 text-sky-400" />
              Bước 1. Chọn Fanpage ({selectedPageIds.length} đã chọn)
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={selectAllEligiblePages}
                className="rounded-lg bg-zinc-800 px-2.5 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700"
              >
                Chọn tất cả sẵn sàng
              </button>
              {selectedPageIds.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedPageIds([]);
                    setPreviewData(null);
                  }}
                  className="rounded-lg px-2 py-1 text-[11px] text-zinc-400 hover:text-zinc-200"
                >
                  Bỏ chọn
                </button>
              )}
            </div>
          </div>

          {/* Quick Page Group chips */}
          {pageGroups.length > 0 && (
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-zinc-500">Chọn nhanh Nhóm Page:</span>
              {pageGroups.map((pg) => (
                <button
                  key={pg.id}
                  type="button"
                  onClick={() => selectEligibleInPageGroup(pg.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-[11px] text-zinc-200 hover:border-sky-500/50 hover:text-sky-300"
                >
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: pg.color || "#38bdf8" }}
                  />
                  + {pg.name} ({pg.page_count})
                </button>
              ))}
            </div>
          )}

          {/* Filter bar */}
          <div className="mt-3 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative min-w-[160px] flex-1">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
                <input
                  type="text"
                  value={pageSearch}
                  onChange={(e) => setPageSearch(e.target.value)}
                  placeholder="Tìm tên Page, ID, Token..."
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 outline-none focus:border-indigo-500"
                />
              </div>
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-zinc-400">
                <input
                  type="checkbox"
                  checked={onlyEligiblePages}
                  onChange={(e) => setOnlyEligiblePages(e.target.checked)}
                  className="accent-indigo-500"
                />
                Chỉ Page sẵn sàng
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <select
                value={selectedTokenId !== null ? String(selectedTokenId) : ""}
                onChange={(e) => {
                  const next = e.target.value ? Number(e.target.value) : null;
                  setSelectedTokenId(next);
                  setPreviewData(null);
                }}
                className="max-w-[195px] rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
                title="Lọc Page gắn Token này và ưu tiên đăng bằng đúng Token đó"
              >
                <option value="">Tất cả Token (tự động)</option>
                {tokenOptions.map((tok) => (
                  <option key={tok.id} value={String(tok.id)}>
                    {tok.is_locked ? "[Khóa] " : tok.used_today ? "[Đã dùng hôm nay] " : ""}
                    {tok.name} ({tok.page_count})
                    {!tok.is_locked && !tok.used_today && tok.days_rested && tok.days_rested > 0
                      ? ` · nghỉ ${tok.days_rested}n`
                      : ""}
                  </option>
                ))}
              </select>

              <select
                value={String(minViewsFilter)}
                onChange={(e) => setMinViewsFilter(Number(e.target.value) || 0)}
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
                title="Lọc các Page có Tổng View từ mức tối thiểu trở lên"
              >
                <option value="0">Tất cả View</option>
                <option value="1000">≥ 1K view</option>
                <option value="5000">≥ 5K view</option>
                <option value="10000">≥ 10K view</option>
                <option value="50000">≥ 50K view</option>
                <option value="100000">≥ 100K view</option>
                <option value="500000">≥ 500K view</option>
              </select>

              <select
                value={pageSortBy}
                onChange={(e) =>
                  setPageSortBy(
                    e.target.value as
                      | "views_desc"
                      | "delta_24h_desc"
                      | "followers_desc"
                      | "name_asc",
                  )
                }
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none focus:border-indigo-500"
                title="Sắp xếp danh sách Page"
              >
                <option value="views_desc">View cao → thấp</option>
                <option value="delta_24h_desc">Tăng trưởng 24h</option>
                <option value="followers_desc">Followers cao</option>
                <option value="name_asc">Tên A → Z</option>
              </select>

              <div className="ml-auto inline-flex items-center gap-1">
                <input
                  type="number"
                  min={1}
                  max={200}
                  value={topPickCount}
                  onChange={(e) => setTopPickCount(e.target.value)}
                  className="w-12 rounded-lg border border-zinc-800 bg-zinc-950 px-1.5 py-1 text-center text-[11px] text-zinc-100 outline-none focus:border-indigo-500"
                  title="Số lượng Page Top đầu cần chọn nhanh"
                />
                <button
                  type="button"
                  onClick={() => selectTopEligiblePages(Number(topPickCount) || 10)}
                  className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20"
                  title="Chọn nhanh N Page sẵn sàng đứng đầu danh sách đang lọc/sắp xếp"
                >
                  Chọn Top
                </button>
              </div>
            </div>

            {activeTokenOption && (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-200">
                <span>
                  Đang lọc &amp; <strong>ưu tiên đăng</strong> bằng Token:{" "}
                  <strong className="text-white">{activeTokenOption.name}</strong>
                  {activeTokenOption.is_locked ? " (đang bị khóa — sẽ tự dự phòng)" : " (tự dự phòng nếu lỗi)"}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedTokenId(null);
                    setPreviewData(null);
                  }}
                  className="shrink-0 text-[10px] underline hover:text-white"
                >
                  Bỏ lọc
                </button>
              </div>
            )}
          </div>

          {/* Page list */}
          <div className="mt-3 max-h-80 space-y-1.5 overflow-y-auto pr-1">
            {targetsQuery.isLoading ? (
              <div className="py-8 text-center text-xs text-zinc-500">Đang tải Fanpage...</div>
            ) : filteredPages.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">Không có Fanpage phù hợp.</div>
            ) : (
              filteredPages.map((p) => {
                const isInCampaign = Boolean(p.in_active_campaign);
                const checked = !isInCampaign && selectedPageIds.includes(p.id);
                const isCooldown = p.effective_status === "locked_post_cooldown";
                const isPostError = p.effective_status === "locked_post_error";
                return (
                  <div
                    key={p.id}
                    onClick={() => {
                      if (!isInCampaign) togglePage(p.id);
                    }}
                    title={
                      isInCampaign
                        ? `Fanpage đang chờ đăng trong chiến dịch "${p.active_campaign_name || ""}" (tự mở khóa lại nếu đăng lỗi hoặc hủy)`
                        : undefined
                    }
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs transition ${
                      isInCampaign
                        ? "cursor-not-allowed border-violet-500/30 bg-violet-950/15 opacity-65"
                        : checked
                          ? "cursor-pointer border-indigo-500/70 bg-indigo-500/10"
                          : "cursor-pointer border-zinc-800/80 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={isInCampaign}
                        onChange={() => {}}
                        className="h-3.5 w-3.5 shrink-0 accent-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
                      />
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 truncate font-medium text-zinc-100">
                          <span className="truncate">{p.name}</span>
                          <CopyPageNameButton pageName={p.name} size="xs" />
                          {isInCampaign && (
                            <span className="inline-flex shrink-0 items-center gap-1 rounded border border-violet-500/40 bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-medium text-violet-300">
                              <Lock className="h-2.5 w-2.5" /> Đang chờ đăng
                            </span>
                          )}
                          {p.page_group_name && (
                            <span
                              className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-normal text-zinc-200"
                              style={{ backgroundColor: `${p.page_group_color || "#3f3f46"}33` }}
                            >
                              {p.page_group_name}
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-zinc-500">
                          <span className="inline-flex items-center gap-1 font-medium text-sky-400">
                            <Eye className="h-3 w-3" />
                            {formatCompactNumber(p.total_reel_views)}
                            {(p.views_delta_24h ?? 0) > 0 && (
                              <span className="text-[10px] text-emerald-400">
                                +{formatCompactNumber(p.views_delta_24h ?? 0)}
                              </span>
                            )}
                          </span>
                          <span>·</span>
                          {isInCampaign ? (
                            <span className="text-violet-300">
                              Chiến dịch: {p.active_campaign_name || `#${p.active_campaign_id}`} (mở khóa lại nếu lỗi/hủy)
                            </span>
                          ) : p.eligible_for_post ? (
                            <span className="text-emerald-400">
                              {activeTokenOption
                                ? `Ưu tiên: ${activeTokenOption.name}`
                                : `Chính: ${p.primary_token_name || p.token_name_for_group}`}
                              {p.backup_token_names.length > 0 && (
                                <span className="ml-1.5 text-sky-400">
                                  (+{p.backup_token_names.length} dự phòng)
                                </span>
                              )}
                            </span>
                          ) : (
                            <span className="text-amber-400">
                              {p.ineligible_reason || p.effective_label}
                              {p.remaining_minutes ? ` (~${p.remaining_minutes}p)` : ""}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1">
                      <ManualPostButton fbPageId={p.fb_page_id} pageName={p.name} size="xs" />
                      {!isInCampaign && isCooldown && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            unlockMutation.mutate(p.id);
                          }}
                          className="inline-flex items-center gap-1 rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[10px] font-medium text-amber-300 hover:bg-amber-500/20"
                          title="Mở khóa nghỉ 5h thủ công"
                        >
                          <Unlock className="h-3 w-3" /> Mở
                        </button>
                      )}
                      {isPostError && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            verifyMutation.mutate(p.id);
                          }}
                          className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[10px] font-medium text-rose-300 hover:bg-rose-500/20"
                          title="Kiểm tra lại quyền đăng bài & Mở khóa"
                        >
                          <ShieldCheck className="h-3 w-3" /> Kiểm tra
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Step 2: Select Unassigned Content Items (1 Video = 1 Page) */}
        <div className="flex flex-col rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
              <Clapperboard className="h-4 w-4 text-emerald-400" />
              Bước 2. Chọn Content chưa gán Page ({selectedContentIds.length}/{readyContentItems.length} sẵn sàng
              {queuedContentCount > 0 ? ` · ${queuedContentCount} đang chờ` : ""})
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={autoPickMatchingContent}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600/20 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-600/30"
              >
                <Sparkles className="h-3 w-3" /> Chọn tự động khớp số Page
              </button>
              {selectedContentIds.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedContentIds([]);
                    setPreviewData(null);
                  }}
                  className="rounded-lg px-2 py-1 text-[11px] text-zinc-400 hover:text-zinc-200"
                >
                  Bỏ chọn
                </button>
              )}
            </div>
          </div>

          <p className="mt-1.5 text-[11px] text-zinc-500">
            Chỉ chọn được video trạng thái <strong className="text-zinc-300">Sẵn sàng</strong> và{" "}
            <strong className="text-zinc-300">chưa thuộc Page nào</strong> (đảm bảo tuyệt đối 1 Video = 1 Page).
            Content đã đưa vào chiến dịch khác sẽ ở trạng thái <strong className="text-violet-300">Đang chờ đăng</strong> và bị khóa chọn.
          </p>

          <div className="relative mt-2.5">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              value={contentSearch}
              onChange={(e) => setContentSearch(e.target.value)}
              placeholder="Tìm tiêu đề truyện, caption, preset..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            />
          </div>

          <div className="mt-3 max-h-80 space-y-1.5 overflow-y-auto pr-1">
            {contentQuery.isLoading ? (
              <div className="py-8 text-center text-xs text-zinc-500">Đang tải Kho Content...</div>
            ) : unassignedItems.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">
                Không còn video mới nào chưa gán Page. Hãy tạo thêm ở tab{" "}
                <strong className="text-zinc-300">Media Studio</strong> hoặc gắn video ở tab{" "}
                <strong className="text-zinc-300">Content</strong>.
              </div>
            ) : (
              unassignedItems.map((ci) => {
                const isQueued = ci.status === "queued";
                const checked = !isQueued && selectedContentIds.includes(ci.id);
                return (
                  <div
                    key={ci.id}
                    onClick={() => {
                      if (!isQueued) toggleContent(ci.id);
                    }}
                    title={
                      isQueued
                        ? `Content đang chờ đăng${ci.active_campaign_name ? ` trong chiến dịch "${ci.active_campaign_name}"` : " trong chiến dịch khác"} (tự mở lại nếu đăng lỗi/hủy)`
                        : undefined
                    }
                    className={`flex items-start gap-2.5 rounded-xl border px-3 py-2 text-xs transition ${
                      isQueued
                        ? "cursor-not-allowed border-violet-500/30 bg-violet-950/15 opacity-65"
                        : checked
                          ? "cursor-pointer border-emerald-500/70 bg-emerald-500/10"
                          : "cursor-pointer border-zinc-800/80 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={isQueued}
                      onChange={() => {}}
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium text-zinc-100">{ci.title}</span>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {isQueued && (
                            <span className="inline-flex items-center gap-1 rounded border border-violet-500/40 bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-medium text-violet-300">
                              <Lock className="h-2.5 w-2.5" /> Đang chờ đăng
                            </span>
                          )}
                          {ci.preset_name && (
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-400">
                              {ci.preset_name}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="mt-0.5 line-clamp-1 text-[11px] text-zinc-400">
                        {isQueued && ci.active_campaign_name
                          ? `Đang nằm trong chiến dịch: ${ci.active_campaign_name}`
                          : ci.caption || "(Chưa có caption)"}
                      </div>
                      <div className="mt-0.5 flex items-center gap-2 text-[10px] text-zinc-500">
                        <span className="inline-flex items-center gap-1 truncate">
                          <Film className="h-3 w-3" /> {ci.video_filename}
                        </span>
                        {ci.first_chapter_url && (
                          <span className="truncate text-emerald-400/80">• Có Link Chương 1</span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* Step 3: Comment, Cooldown, Schedule & Preview */}
      <div className="space-y-4 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
          <MessageSquareText className="h-4 w-4 text-amber-400" />
          Bước 3. Chọn chế độ Token, Comment Chương 1, Nghỉ 5h &amp; Xem trước ghép cặp 1-1
        </div>

        <TokenDistributionModePicker
          compact
          value={tokenDistributionMode}
          onChange={(mode) => {
            setTokenDistributionMode(mode);
            setPreviewData(null);
          }}
        />

        <div className="grid gap-3 md:grid-cols-4">
          <div>
            <label className="mb-1 block text-[11px] text-zinc-400">Tên chiến dịch (tùy chọn)</label>
            <input
              type="text"
              value={campaignName}
              onChange={(e) => setCampaignName(e.target.value)}
              placeholder="VD: Đợt tối 19h"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            />
          </div>

          <div>
            <label className="mb-1 flex items-center justify-between text-[11px] text-zinc-400">
              <span>Tiền tố Comment Chương 1</span>
              <label className="inline-flex cursor-pointer items-center gap-1 text-emerald-400">
                <input
                  type="checkbox"
                  checked={commentEnabled}
                  onChange={(e) => {
                    setCommentEnabled(e.target.checked);
                    setPreviewData(null);
                  }}
                  className="accent-emerald-500"
                />
                Bật
              </label>
            </label>
            <input
              type="text"
              value={commentPrefix}
              disabled={!commentEnabled}
              onChange={(e) => {
                setCommentPrefix(e.target.value);
                setPreviewData(null);
              }}
              placeholder="FULL STORY"
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500 disabled:opacity-40"
            />
          </div>

          <div>
            <label className="mb-1 flex items-center gap-1 text-[11px] text-zinc-400">
              <Clock className="h-3 w-3 text-amber-400" />
              Nghỉ mỗi Page sau đăng (giờ)
            </label>
            <input
              type="number"
              step="0.5"
              min="0"
              max="168"
              value={cooldownHours}
              onChange={(e) => setCooldownHours(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            />
          </div>

          <div>
            <label className="mb-1 flex items-center gap-1 text-[11px] text-zinc-400">
              <CalendarClock className="h-3 w-3 text-sky-400" />
              Hẹn giờ (trống = Đăng ngay)
            </label>
            <input
              type="datetime-local"
              value={scheduledLocal}
              onChange={(e) => setScheduledLocal(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-400">
            <span>
              Đã chọn <strong className="text-white">{selectedPageIds.length}</strong> Fanpage &amp;{" "}
              <strong className="text-white">
                {selectedContentIds.length > 0
                  ? `${selectedContentIds.length} video chỉ định`
                  : "tự động lấy từ Kho Content chưa gán Page"}
              </strong>
              .
            </span>
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-fuchsia-500/30 bg-fuchsia-500/10 px-2.5 py-1 text-[11px] font-medium text-fuchsia-200">
              <input
                type="checkbox"
                checked={isAiGenerated}
                onChange={(e) => setIsAiGenerated(e.target.checked)}
                className="accent-fuchsia-500"
              />
              <Sparkles className="h-3 w-3 text-fuchsia-400" />
              Gắn nhãn AI (AI info)
            </label>
            <label
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 text-[11px] font-medium text-sky-200"
              title="Lọc bỏ mọi đường dẫn URL khỏi caption khi đăng; vẫn giữ Link Chương 1 để gửi ở Bình luận đầu tiên"
            >
              <input
                type="checkbox"
                checked={stripLinkFromCaption}
                onChange={(e) => {
                  setStripLinkFromCaption(e.target.checked);
                  setPreviewData(null);
                }}
                className="accent-sky-500"
              />
              <Link2Off className="h-3 w-3 text-sky-400" />
              Không ghép link vào caption
            </label>
            {commentEnabled && (
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-200">
                <input
                  type="checkbox"
                  checked={commentMode === "immediate"}
                  onChange={(e) =>
                    setCommentMode(e.target.checked ? "immediate" : "after_all")
                  }
                  className="accent-amber-500"
                />
                <Zap className="h-3 w-3 text-amber-400" />
                Đăng xong bài nào comment luôn bài đó
              </label>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => previewMutation.mutate()}
              disabled={previewMutation.isPending || selectedPageIds.length === 0}
              className="inline-flex items-center gap-2 rounded-xl border border-indigo-500/40 bg-indigo-500/15 px-4 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-40"
            >
              {previewMutation.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Eye className="h-3.5 w-3.5" />
              )}
              Xem trước ghép cặp (1-1)
            </button>

            {previewData && readyPreviewCount > 0 && (
              <button
                type="button"
                onClick={() => launchMutation.mutate()}
                disabled={launchMutation.isPending}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-5 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {launchMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Send className="h-3.5 w-3.5" />
                )}
                {scheduledLocal
                  ? `Lên lịch đăng ${readyPreviewCount} Reels`
                  : `Bắt đầu đăng ${readyPreviewCount} Reels`}
              </button>
            )}
          </div>
        </div>

        {/* Preview Table */}
        {previewData && (
          <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 bg-zinc-900/70 px-4 py-2.5 text-xs">
              <div className="flex items-center gap-2 font-medium text-zinc-200">
                <CheckSquare className="h-4 w-4 text-emerald-400" />
                Bảng ghép cặp 1 Video = 1 Page (Tự động Chính → Dự phòng)
              </div>
              <div className="flex items-center gap-3 text-[11px]">
                <span className="text-emerald-400">Sẵn sàng: {previewData.ready_count}</span>
                {previewData.blocked_count > 0 && (
                  <span className="text-rose-400">Bị chặn: {previewData.blocked_count}</span>
                )}
                {previewData.unmatched_pages_count > 0 && (
                  <span className="text-amber-400">
                    Thiếu video: {previewData.unmatched_pages_count}
                  </span>
                )}
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-zinc-800/80 text-[11px] text-zinc-400">
                  <tr>
                    <th className="px-3 py-2">Fanpage</th>
                    <th className="px-3 py-2">Token (Chính / Dự phòng)</th>
                    <th className="px-3 py-2">Video Content (1-1)</th>
                    <th className="px-3 py-2">First Comment</th>
                    <th className="px-3 py-2">Trạng thái</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {previewData.rows.map((r, i) => (
                    <tr key={`${r.page_id}-${i}`} className="hover:bg-zinc-900/40">
                      <td className="px-3 py-2 font-medium text-zinc-100">{r.page_name}</td>
                      <td className="px-3 py-2">
                        <div className="text-zinc-200">{r.token_name || "—"}</div>
                        {r.backup_token_names && r.backup_token_names.length > 0 && (
                          <div className="text-[10px] text-sky-400">
                            Dự phòng: {r.backup_token_names.join(" → ")}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        {r.content_title ? (
                          <div>
                            <div className="text-zinc-200">{r.content_title}</div>
                            <div className="text-[10px] text-zinc-500">{r.video_filename}</div>
                            {r.caption_preview && (
                              <div
                                className="mt-0.5 max-w-xs truncate text-[10px] text-zinc-400"
                                title={r.caption_preview}
                              >
                                Caption: {r.caption_preview}
                              </div>
                            )}
                          </div>
                        ) : (
                          <span className="text-zinc-500">—</span>
                        )}
                      </td>
                      <td className="max-w-xs truncate px-3 py-2 font-mono text-[11px] text-emerald-300/90">
                        {r.comment_preview || <span className="text-zinc-500">(Không bình luận)</span>}
                      </td>
                      <td className="px-3 py-2">
                        {r.ready ? (
                          <span className="inline-flex items-center gap-1 rounded-md bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-300">
                            <CheckCircle2 className="h-3 w-3" /> Sẵn sàng
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-md bg-rose-500/15 px-2 py-0.5 text-[11px] text-rose-300">
                            <AlertTriangle className="h-3 w-3" /> {r.warning || "Không hợp lệ"}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
