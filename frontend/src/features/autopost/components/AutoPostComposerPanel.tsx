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
  KeyRound,
  Layers,
  Loader2,
  MessageSquareText,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Unlock,
} from "lucide-react";
import { unlockPage, verifyUnlockPage } from "../../analytics/api";
import { fetchContentItems } from "../../content/api";
import {
  createAutoPostCampaign,
  fetchAutoPostSettings,
  fetchAutoPostTargets,
  previewAutoPostCampaign,
} from "../api";
import { describeShiftTimePeriod, pickTokenGroupForTime } from "../shiftUtils";
import type { AutoPostPreviewResponse } from "../types";

interface AutoPostComposerPanelProps {
  onCampaignCreated: (campaignId: number) => void;
}

export function AutoPostComposerPanel({ onCampaignCreated }: AutoPostComposerPanelProps) {
  const queryClient = useQueryClient();

  const settingsQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
  });

  const [tokenGroupId, setTokenGroupId] = useState<number | null>(null);
  const [isManualShift, setIsManualShift] = useState(false);
  const [selectedPageIds, setSelectedPageIds] = useState<number[]>([]);
  const [selectedContentIds, setSelectedContentIds] = useState<number[]>([]);
  const [pageSearch, setPageSearch] = useState("");
  const [contentSearch, setContentSearch] = useState("");
  const [onlyEligiblePages, setOnlyEligiblePages] = useState(false);

  const [campaignName, setCampaignName] = useState("");
  const [commentEnabled, setCommentEnabled] = useState(true);
  const [commentPrefix, setCommentPrefix] = useState("FULL STORY");
  const [cooldownHours, setCooldownHours] = useState("5");
  const [scheduledLocal, setScheduledLocal] = useState("");

  const [previewData, setPreviewData] = useState<AutoPostPreviewResponse | null>(null);
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setCommentEnabled(s.default_comment_enabled);
    setCommentPrefix(s.default_comment_prefix || "FULL STORY");
    setCooldownHours(String(s.default_cooldown_hours));
  }, [settingsQuery.data]);

  const targetsQuery = useQuery({
    queryKey: ["autopost-targets", tokenGroupId],
    queryFn: () => fetchAutoPostTargets(tokenGroupId),
  });

  const contentQuery = useQuery({
    queryKey: ["autopost-unassigned-content", contentSearch],
    queryFn: () =>
      fetchContentItems({
        status: "ready",
        unassigned_only: true,
        search: contentSearch || undefined,
        limit: 200,
      }),
  });

  const pages = targetsQuery.data?.pages ?? [];
  const pageGroups = targetsQuery.data?.page_groups ?? [];
  const tokenGroups = targetsQuery.data?.token_groups ?? [];
  const unassignedItems = contentQuery.data?.items ?? [];

  useEffect(() => {
    if (isManualShift || tokenGroups.length === 0) return;
    const matched = pickTokenGroupForTime(tokenGroups, scheduledLocal);
    if (matched && matched.id !== tokenGroupId) {
      setTokenGroupId(matched.id);
      setPreviewData(null);
    }
  }, [isManualShift, tokenGroups, scheduledLocal, tokenGroupId]);

  const filteredPages = useMemo(() => {
    const q = pageSearch.trim().toLowerCase();
    return pages.filter((p) => {
      if (onlyEligiblePages && !p.eligible_for_post) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        p.fb_page_id.toLowerCase().includes(q) ||
        (p.page_group_name || "").toLowerCase().includes(q)
      );
    });
  }, [pages, pageSearch, onlyEligiblePages]);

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
      if (!tokenGroupId) throw new Error("Hãy chọn Nhóm Token trước.");
      if (selectedPageIds.length === 0) throw new Error("Hãy chọn ít nhất 1 Fanpage đích.");
      return previewAutoPostCampaign({
        token_group_id: tokenGroupId,
        page_ids: selectedPageIds,
        content_item_ids: selectedContentIds.length > 0 ? selectedContentIds : undefined,
        comment_enabled: commentEnabled,
        comment_prefix: commentPrefix.trim() || "FULL STORY",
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
      if (!tokenGroupId) throw new Error("Chưa chọn Nhóm Token.");
      const readyRows = (previewData?.rows ?? []).filter(
        (r) => r.ready && r.content_item_id !== null,
      );
      if (readyRows.length === 0) {
        throw new Error("Không có cặp Page - Video nào sẵn sàng để đăng.");
      }
      const scheduledIso = scheduledLocal ? new Date(scheduledLocal).toISOString() : null;
      return createAutoPostCampaign({
        name: campaignName.trim() || null,
        token_group_id: tokenGroupId,
        pairs: readyRows.map((r) => ({
          page_id: r.page_id,
          content_item_id: r.content_item_id!,
        })),
        cooldown_hours: Math.max(0, Number(cooldownHours) || 0),
        comment_enabled: commentEnabled,
        comment_prefix: commentPrefix.trim() || "FULL STORY",
        scheduled_at: scheduledIso,
      });
    },
    onSuccess: (camp) => {
      setPreviewData(null);
      setSelectedPageIds([]);
      setSelectedContentIds([]);
      setCampaignName("");
      setScheduledLocal("");
      setIsManualShift(false);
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
    setPreviewData(null);
    setSelectedPageIds((prev) =>
      prev.includes(pid) ? prev.filter((id) => id !== pid) : [...prev, pid],
    );
  };

  const selectEligibleInPageGroup = (groupId: number) => {
    setPreviewData(null);
    const groupPageIds = pages
      .filter((p) => p.page_group_id === groupId && p.eligible_for_post)
      .map((p) => p.id);
    setSelectedPageIds((prev) => Array.from(new Set([...prev, ...groupPageIds])));
  };

  const selectAllEligiblePages = () => {
    setPreviewData(null);
    setSelectedPageIds(filteredPages.filter((p) => p.eligible_for_post).map((p) => p.id));
  };

  const toggleContent = (cid: number) => {
    setPreviewData(null);
    setSelectedContentIds((prev) =>
      prev.includes(cid) ? prev.filter((id) => id !== cid) : [...prev, cid],
    );
  };

  const autoPickMatchingContent = () => {
    setPreviewData(null);
    const needed = Math.max(selectedPageIds.length, 1);
    setSelectedContentIds(unassignedItems.slice(0, needed).map((c) => c.id));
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

      {/* Step 1: Select Token Group */}
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
            <KeyRound className="h-4 w-4 text-indigo-400" />
            Bước 1. Chọn Nhóm Token đăng bài
            {tokenGroups.length > 0 && (
              <span className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-[10px] font-normal normal-case text-indigo-200">
                {isManualShift
                  ? "Đã chọn thủ công"
                  : `Tự chọn theo giờ: ${describeShiftTimePeriod(scheduledLocal)}`}
              </span>
            )}
            {isManualShift && (
              <button
                type="button"
                onClick={() => setIsManualShift(false)}
                className="text-[11px] font-normal normal-case text-sky-400 hover:underline"
              >
                Theo giờ lại
              </button>
            )}
          </div>
          <span className="text-[11px] text-zinc-500">
            Lỗi Token sẽ tự khóa Token đó ở tab Token; lỗi Page sẽ khóa riêng Page đó.
          </span>
        </div>

        {tokenGroups.length === 0 ? (
          <div className="mt-3 rounded-xl border border-dashed border-zinc-800 p-4 text-xs text-zinc-400">
            Chưa có Nhóm Token nào. Hãy vào tab <strong className="text-zinc-200">Token</strong> để thêm System User Token.
          </div>
        ) : (
          <div className="mt-3 flex flex-wrap gap-2">
            {tokenGroups.map((tg) => {
              const active = tg.id === tokenGroupId;
              return (
                <button
                  key={tg.id}
                  type="button"
                  onClick={() => {
                    setIsManualShift(true);
                    setTokenGroupId(tg.id);
                    setPreviewData(null);
                  }}
                  className={`flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs transition ${
                    active
                      ? "border-indigo-500 bg-indigo-500/15 text-white ring-1 ring-indigo-500/40"
                      : "border-zinc-800 bg-zinc-950/60 text-zinc-300 hover:border-zinc-700"
                  }`}
                >
                  <span
                    className="h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: tg.color || "#6366f1" }}
                  />
                  <span className="font-medium">{tg.name}</span>
                  <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                    {tg.active_token_count}/{tg.token_count} Token
                  </span>
                  {tg.locked_token_count > 0 && (
                    <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] text-rose-300">
                      {tg.locked_token_count} khóa
                    </span>
                  )}
                  <span className="text-[10px] text-zinc-500">{tg.unique_page_count} Page</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Step 2 & Step 3 side-by-side */}
      <div className="grid gap-5 lg:grid-cols-2">
        {/* Step 2: Select Target Pages / Page Groups */}
        <div className="flex flex-col rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
              <Layers className="h-4 w-4 text-sky-400" />
              Bước 2. Chọn Fanpage / Nhóm Page ({selectedPageIds.length} đã chọn)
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
          <div className="mt-3 flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
              <input
                type="text"
                value={pageSearch}
                onChange={(e) => setPageSearch(e.target.value)}
                placeholder="Tìm tên Page, ID, nhóm..."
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

          {/* Page list */}
          <div className="mt-3 max-h-80 space-y-1.5 overflow-y-auto pr-1">
            {targetsQuery.isLoading ? (
              <div className="py-8 text-center text-xs text-zinc-500">Đang tải Fanpage...</div>
            ) : filteredPages.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-500">Không có Fanpage phù hợp.</div>
            ) : (
              filteredPages.map((p) => {
                const checked = selectedPageIds.includes(p.id);
                const isCooldown = p.effective_status === "locked_post_cooldown";
                const isPostError = p.effective_status === "locked_post_error";
                return (
                  <div
                    key={p.id}
                    onClick={() => togglePage(p.id)}
                    className={`flex cursor-pointer items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs transition ${
                      checked
                        ? "border-indigo-500/70 bg-indigo-500/10"
                        : "border-zinc-800/80 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {}}
                        className="h-3.5 w-3.5 shrink-0 accent-indigo-500"
                      />
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 truncate font-medium text-zinc-100">
                          <span className="truncate">{p.name}</span>
                          {p.page_group_name && (
                            <span
                              className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-normal text-zinc-200"
                              style={{ backgroundColor: `${p.page_group_color || "#3f3f46"}33` }}
                            >
                              {p.page_group_name}
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 text-[11px] text-zinc-500">
                          {p.eligible_for_post ? (
                            <span className="text-emerald-400">
                              Sẵn sàng · Token: {p.token_name_for_group}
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

                    <div className="flex shrink-0 items-center gap-1.5">
                      {isCooldown && (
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

        {/* Step 3: Select Unassigned Content Items (1 Video = 1 Page) */}
        <div className="flex flex-col rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
              <Clapperboard className="h-4 w-4 text-emerald-400" />
              Bước 3. Chọn Content chưa gán Page ({selectedContentIds.length}/{unassignedItems.length})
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
            Chỉ hiển thị video trạng thái <strong className="text-zinc-300">Sẵn sàng</strong> và{" "}
            <strong className="text-zinc-300">chưa thuộc Page nào</strong> (đảm bảo tuyệt đối 1 Video = 1 Page).
            Nếu bỏ trống, hệ thống sẽ tự ghép lần lượt theo thứ tự kho.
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
                const checked = selectedContentIds.includes(ci.id);
                return (
                  <div
                    key={ci.id}
                    onClick={() => toggleContent(ci.id)}
                    className={`flex cursor-pointer items-start gap-2.5 rounded-xl border px-3 py-2 text-xs transition ${
                      checked
                        ? "border-emerald-500/70 bg-emerald-500/10"
                        : "border-zinc-800/80 bg-zinc-950/60 hover:border-zinc-700"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => {}}
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-emerald-500"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium text-zinc-100">{ci.title}</span>
                        {ci.preset_name && (
                          <span className="shrink-0 rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-400">
                            {ci.preset_name}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 line-clamp-1 text-[11px] text-zinc-400">
                        {ci.caption || "(Chưa có caption)"}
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

      {/* Step 4: Comment, Cooldown, Schedule & Preview */}
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4 space-y-4">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-300">
          <MessageSquareText className="h-4 w-4 text-amber-400" />
          Bước 4. Cấu hình Comment Chương 1, Nghỉ 5h &amp; Xem trước ghép cặp 1-1
        </div>

        <div className="grid gap-3 md:grid-cols-4">
          <div>
            <label className="mb-1 block text-[11px] text-zinc-400">Tên chiến dịch (tùy chọn)</label>
            <input
              type="text"
              value={campaignName}
              onChange={(e) => setCampaignName(e.target.value)}
              placeholder="VD: Đợt tối 19h Ca A"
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
          <div className="text-xs text-zinc-400">
            Đã chọn <strong className="text-white">{selectedPageIds.length}</strong> Fanpage &amp;{" "}
            <strong className="text-white">
              {selectedContentIds.length > 0
                ? `${selectedContentIds.length} video chỉ định`
                : "tự động lấy từ Kho Content chưa gán Page"}
            </strong>
            .
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => previewMutation.mutate()}
              disabled={previewMutation.isPending || !tokenGroupId || selectedPageIds.length === 0}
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
                Bảng ghép cặp 1 Video = 1 Page ({previewData.token_group_name})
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
                    <th className="px-3 py-2">Token</th>
                    <th className="px-3 py-2">Video Content (1-1)</th>
                    <th className="px-3 py-2">First Comment</th>
                    <th className="px-3 py-2">Trạng thái</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {previewData.rows.map((r, i) => (
                    <tr key={`${r.page_id}-${i}`} className="hover:bg-zinc-900/40">
                      <td className="px-3 py-2 font-medium text-zinc-100">{r.page_name}</td>
                      <td className="px-3 py-2 text-zinc-400">{r.token_name || "—"}</td>
                      <td className="px-3 py-2">
                        {r.content_title ? (
                          <div>
                            <div className="text-zinc-200">{r.content_title}</div>
                            <div className="text-[10px] text-zinc-500">{r.video_filename}</div>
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
