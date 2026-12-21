import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Crop,
  Gauge,
  Globe,
  Image as ImageIcon,
  Loader2,
  MessageSquareText,
  Repeat,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Trash2,
  Trophy,
  Wifi,
  Zap,
} from "lucide-react";
import { fetchAutoPostSettings, testAutoPostProxy, updateAutoPostSettings } from "../api";
import type {
  AutoPostProxyTestResponse,
  AvatarCropMode,
  CommentMode,
  TokenDistributionMode,
} from "../types";

export function AutoPostSettingsPanel() {
  const queryClient = useQueryClient();
  const settingsQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
  });

  const [cooldownHours, setCooldownHours] = useState<string>("5");
  const [topViewsLimit, setTopViewsLimit] = useState<string>("3");
  const [commentEnabled, setCommentEnabled] = useState<boolean>(true);
  const [commentPrefix, setCommentPrefix] = useState<string>("FULL STORY");
  const [defaultCommentMode, setDefaultCommentMode] = useState<CommentMode>("after_all");
  const [defaultIsAiGenerated, setDefaultIsAiGenerated] = useState<boolean>(true);
  const [delayMin, setDelayMin] = useState<string>("60");
  const [delayMax, setDelayMax] = useState<string>("120");
  const [commentDelayMin, setCommentDelayMin] = useState<string>("30");
  const [commentDelayMax, setCommentDelayMax] = useState<string>("60");
  const [maxPostsPerHour, setMaxPostsPerHour] = useState<string>("8");
  const [tokenDistributionMode, setTokenDistributionMode] =
    useState<TokenDistributionMode>("round_robin");
  const [error368Threshold, setError368Threshold] = useState<number>(2);
  const [autoDeleteSuspendedPages, setAutoDeleteSuspendedPages] = useState<boolean>(true);
  const [autoSetAvatar, setAutoSetAvatar] = useState<boolean>(true);
  const [avatarCropMode, setAvatarCropMode] = useState<AvatarCropMode>("square_center");
  const [avatarDelayMin, setAvatarDelayMin] = useState<string>("30");
  const [avatarDelayMax, setAvatarDelayMax] = useState<string>("60");
  const [proxyEnabled, setProxyEnabled] = useState<boolean>(false);
  const [proxyRawInput, setProxyRawInput] = useState<string>("");
  const [proxyTestResult, setProxyTestResult] = useState<AutoPostProxyTestResponse | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setCooldownHours(String(s.default_cooldown_hours));
    setTopViewsLimit(String(s.default_top_views_limit));
    setCommentEnabled(s.default_comment_enabled);
    setCommentPrefix(s.default_comment_prefix);
    setDefaultCommentMode(s.default_comment_mode ?? "after_all");
    setDefaultIsAiGenerated(s.default_is_ai_generated ?? true);
    setDelayMin(String(s.delay_min_seconds));
    setDelayMax(String(s.delay_max_seconds));
    setCommentDelayMin(String(s.comment_delay_min_seconds ?? 30));
    setCommentDelayMax(String(s.comment_delay_max_seconds ?? 60));
    setMaxPostsPerHour(String(s.max_posts_per_token_per_hour ?? 8));
    setTokenDistributionMode(s.token_distribution_mode ?? "round_robin");
    setError368Threshold(s.error_368_token_lock_threshold ?? 2);
    setAutoDeleteSuspendedPages(s.auto_delete_suspended_pages ?? true);
    setAutoSetAvatar(s.auto_set_avatar_on_first_post ?? true);
    setAvatarCropMode(s.avatar_crop_mode ?? "square_center");
    setAvatarDelayMin(String(s.avatar_delay_min_seconds ?? 30));
    setAvatarDelayMax(String(s.avatar_delay_max_seconds ?? 60));
    setProxyEnabled(Boolean(s.proxy_enabled));
  }, [settingsQuery.data]);

  const saveMutation = useMutation({
    mutationFn: () =>
      updateAutoPostSettings({
        default_cooldown_hours: Math.max(0, Number(cooldownHours) || 0),
        default_top_views_limit: Math.max(1, Math.min(50, Number(topViewsLimit) || 3)),
        default_comment_enabled: commentEnabled,
        default_comment_prefix: commentPrefix.trim() || "FULL STORY",
        default_comment_mode: defaultCommentMode,
        default_is_ai_generated: defaultIsAiGenerated,
        delay_min_seconds: Math.max(0, Math.min(3600, Number(delayMin) || 0)),
        delay_max_seconds: Math.max(0, Math.min(3600, Number(delayMax) || 0)),
        comment_delay_min_seconds: Math.max(0, Math.min(1800, Number(commentDelayMin) || 0)),
        comment_delay_max_seconds: Math.max(0, Math.min(1800, Number(commentDelayMax) || 0)),
        max_posts_per_token_per_hour: Math.max(0, Math.min(60, Number(maxPostsPerHour) || 0)),
        token_distribution_mode: tokenDistributionMode,
        error_368_token_lock_threshold: Math.max(1, Math.min(5, error368Threshold)),
        auto_delete_suspended_pages: autoDeleteSuspendedPages,
        auto_set_avatar_on_first_post: autoSetAvatar,
        avatar_crop_mode: avatarCropMode,
        avatar_delay_min_seconds: Math.max(0, Math.min(1800, Number(avatarDelayMin) || 0)),
        avatar_delay_max_seconds: Math.max(0, Math.min(1800, Number(avatarDelayMax) || 0)),
        proxy_enabled: proxyEnabled,
        proxy_raw: proxyRawInput.trim() ? proxyRawInput.trim() : undefined,
      }),
    onSuccess: () => {
      setProxyRawInput("");
      void queryClient.invalidateQueries({ queryKey: ["autopost-settings"] });
      setSavedNotice("Đã lưu cài đặt Auto Post thành công!");
      setTimeout(() => setSavedNotice(null), 3500);
    },
  });

  const clearProxyMutation = useMutation({
    mutationFn: () => updateAutoPostSettings({ clear_proxy: true, proxy_enabled: false }),
    onSuccess: () => {
      setProxyRawInput("");
      setProxyEnabled(false);
      setProxyTestResult(null);
      void queryClient.invalidateQueries({ queryKey: ["autopost-settings"] });
      setSavedNotice("Đã xóa cấu hình Proxy và chuyển về kết nối trực tiếp.");
      setTimeout(() => setSavedNotice(null), 3500);
    },
  });

  const testProxyMutation = useMutation({
    mutationFn: () => testAutoPostProxy(proxyRawInput.trim() || null),
    onSuccess: (res) => {
      setProxyTestResult(res);
    },
    onError: (err) => {
      setProxyTestResult({
        ok: false,
        outbound_ip: null,
        latency_ms: null,
        meta_reachable: false,
        meta_latency_ms: null,
        proxy_masked: null,
        message: (err as Error).message,
      });
    },
  });

  if (settingsQuery.isLoading) {
    return (
      <div className="flex items-center justify-center py-12 text-sm text-zinc-400">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Đang tải cấu hình...
      </div>
    );
  }

  return (
    <div className="max-w-2xl space-y-5">
      <div className="space-y-5 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex items-center gap-2.5 border-b border-zinc-800 pb-3.5">
          <Sliders className="h-4 w-4 text-indigo-400" />
          <div>
            <h3 className="text-sm font-semibold text-white">Cấu hình mặc định Auto Post Reels</h3>
            <p className="text-xs text-zinc-400">
              Tích hợp cơ chế bảo vệ BM: tự dừng toàn bộ chiến dịch khi dính #368 / Usage &gt; 70% và tách 2 pha Đăng bài → Bình luận.
            </p>
          </div>
        </div>

        {/* 5h Page Cooldown & Top N */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <Clock className="h-3.5 w-3.5 text-amber-400" />
              Thời gian nghỉ giãn cách theo Page (giờ)
            </label>
            <input
              type="number"
              step="0.5"
              min="0"
              max="168"
              value={cooldownHours}
              onChange={(e) => setCooldownHours(e.target.value)}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
            />
            <p className="text-[11px] text-zinc-500">
              Mặc định 5 giờ. Sau khi Page đăng thành công 1 bài, Page đó sẽ tạm khóa chờ hết giờ (vẫn cho mở thủ công).
            </p>
          </div>

          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <Trophy className="h-3.5 w-3.5 text-amber-400" />
              Số lượng bài Top View hiển thị (Top N)
            </label>
            <input
              type="number"
              min="1"
              max="50"
              value={topViewsLimit}
              onChange={(e) => setTopViewsLimit(e.target.value)}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
            />
            <p className="text-[11px] text-zinc-500">
              Mặc định Top 3 bài view cao nhất của từng Fanpage khi bấm nút "Đăng lại Top View".
            </p>
          </div>
        </div>

        {/* First Comment (Phase 2) */}
        <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/60 p-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-zinc-200">
            <input
              type="checkbox"
              checked={commentEnabled}
              onChange={(e) => setCommentEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-indigo-500"
            />
            <MessageSquareText className="h-3.5 w-3.5 text-emerald-400" />
            Tự động đăng bình luận đầu tiên kèm Link Chương 1
          </label>
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-300">
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              Thời điểm bình luận mặc định
            </div>
            <div className="grid gap-2.5 sm:grid-cols-2">
              <button
                type="button"
                disabled={!commentEnabled}
                onClick={() => setDefaultCommentMode("after_all")}
                className={`rounded-lg border p-3 text-left transition disabled:opacity-45 ${
                  defaultCommentMode === "after_all"
                    ? "border-emerald-500 bg-emerald-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="text-xs font-semibold">Đăng hết rồi mới comment (2 pha)</div>
                <p className="mt-1 text-[11px] text-zinc-400">
                  Đăng xong toàn bộ Reels trước, sau đó mới quay lại bình luận giãn cách từng bài.
                </p>
              </button>
              <button
                type="button"
                disabled={!commentEnabled}
                onClick={() => setDefaultCommentMode("immediate")}
                className={`rounded-lg border p-3 text-left transition disabled:opacity-45 ${
                  defaultCommentMode === "immediate"
                    ? "border-amber-500 bg-amber-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="text-xs font-semibold">Đăng xong comment luôn</div>
                <p className="mt-1 text-[11px] text-zinc-400">
                  Đăng thành công bài nào thì bình luận luôn cho bài đó, không đợi đăng hết chiến dịch.
                </p>
              </button>
            </div>
          </div>
          <div className="space-y-1.5">
            <label className="block text-xs text-zinc-400">
              Tiền tố bình luận (chữ trước dấu hai chấm, mặc định <code className="text-zinc-200">FULL STORY</code>)
            </label>
            <input
              type="text"
              value={commentPrefix}
              onChange={(e) => setCommentPrefix(e.target.value)}
              placeholder="FULL STORY"
              className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
            />
            <div className="text-[11px] text-emerald-400/90">
              Định dạng thực tế:{" "}
              <code className="rounded bg-emerald-500/10 px-1.5 py-0.5">
                {(commentPrefix.trim() || "FULL STORY").replace(/:+$/, "")}: https://link-chuong-1...
              </code>
            </div>
          </div>

          <div className="grid gap-3 pt-1 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="text-[11px] font-medium text-zinc-300">
                Giãn cách trước khi Comment tối thiểu (giây)
              </label>
              <input
                type="number"
                min="0"
                max="1800"
                value={commentDelayMin}
                onChange={(e) => setCommentDelayMin(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] font-medium text-zinc-300">
                Giãn cách trước khi Comment tối đa (giây)
              </label>
              <input
                type="number"
                min="0"
                max="1800"
                value={commentDelayMax}
                onChange={(e) => setCommentDelayMax(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>
          </div>
          <p className="text-[11px] text-zinc-500">
            Mặc định 30–60 giây (đặt <code>0</code> để bình luận ngay tức thì). Áp dụng cho cả chế độ 2 pha lẫn chế độ Đăng xong comment luôn để giảm lỗi Meta đang xử lý video.
          </p>
        </div>

        {/* AI Self-Disclosure Label ("AI info") */}
        <div className="space-y-2 rounded-xl border border-fuchsia-500/25 bg-fuchsia-950/15 p-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-fuchsia-200">
            <input
              type="checkbox"
              checked={defaultIsAiGenerated}
              onChange={(e) => setDefaultIsAiGenerated(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-fuchsia-500"
            />
            <Sparkles className="h-3.5 w-3.5 text-fuchsia-400" />
            Tự động gắn nhãn AI (AI info) khi đăng Reels
          </label>
          <p className="text-[11px] text-zinc-400">
            Mặc định bật. Khi xuất bản Reels qua Meta Graph API, hệ thống tự gửi{" "}
            <code className="rounded bg-fuchsia-500/15 px-1 py-0.5 text-fuchsia-200">is_ai_generated=true</code>{" "}
            để Facebook hiển thị nhãn minh bạch nội dung AI (có thể bật/tắt riêng cho từng chiến dịch).
          </p>
        </div>

        {/* First-Post Auto Avatar from Video Preview Frame */}
        <div className="space-y-3 rounded-xl border border-indigo-500/25 bg-indigo-950/15 p-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-indigo-200">
            <input
              type="checkbox"
              checked={autoSetAvatar}
              onChange={(e) => setAutoSetAvatar(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-indigo-500"
            />
            <ImageIcon className="h-3.5 w-3.5 text-indigo-400" />
            Tự động đặt Avatar Page từ frame preview video (chỉ bài đăng đầu tiên)
          </label>
          <p className="text-[11px] text-zinc-400">
            Khi đăng bài mới đầu tiên lên Page mới (0 bài đăng, chưa từng tự đổi avatar), hệ thống cắt frame preview đầu tiên của video để đặt ảnh đại diện Page, nghỉ chờ rồi mới đăng Reels. Các bài sau &amp; bài Đăng lại / Top View sẽ tự động bỏ qua.
          </p>

          <div className={`space-y-3 pt-1 ${!autoSetAvatar ? "opacity-50" : ""}`}>
            <div className="space-y-1.5">
              <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-300">
                <Crop className="h-3.5 w-3.5 text-indigo-400" />
                Kiểu cắt khung hình Avatar (lưu cố định cho mọi lần đăng sau)
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                <button
                  type="button"
                  disabled={!autoSetAvatar}
                  onClick={() => setAvatarCropMode("square_center")}
                  className={`rounded-lg border p-3 text-left transition ${
                    avatarCropMode === "square_center"
                      ? "border-indigo-500 bg-indigo-500/15 text-white"
                      : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs font-semibold">
                    <span>Cắt vuông chính giữa (1:1)</span>
                    <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] text-indigo-300">
                      Khuyên dùng
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-zinc-400">
                    Cắt chính giữa 720×720px vừa khít hình tròn Avatar Facebook, không bị lệch khung.
                  </p>
                </button>

                <button
                  type="button"
                  disabled={!autoSetAvatar}
                  onClick={() => setAvatarCropMode("original_frame")}
                  className={`rounded-lg border p-3 text-left transition ${
                    avatarCropMode === "original_frame"
                      ? "border-indigo-500 bg-indigo-500/15 text-white"
                      : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                  }`}
                >
                  <div className="text-xs font-semibold">Giữ nguyên khung preview gốc</div>
                  <p className="mt-1 text-[11px] text-zinc-400">
                    Giữ nguyên tỉ lệ gốc 9:16 của frame preview video và để Facebook tự căn khung.
                  </p>
                </button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-zinc-300">
                  Thời gian nghỉ chờ sau đổi Avatar tối thiểu (giây)
                </label>
                <input
                  type="number"
                  min="0"
                  max="1800"
                  disabled={!autoSetAvatar}
                  value={avatarDelayMin}
                  onChange={(e) => setAvatarDelayMin(e.target.value)}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500 disabled:opacity-50"
                />
              </div>
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-zinc-300">
                  Thời gian nghỉ chờ sau đổi Avatar tối đa (giây)
                </label>
                <input
                  type="number"
                  min="0"
                  max="1800"
                  disabled={!autoSetAvatar}
                  value={avatarDelayMax}
                  onChange={(e) => setAvatarDelayMax(e.target.value)}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500 disabled:opacity-50"
                />
              </div>
            </div>
            <p className="text-[11px] text-zinc-500">
              Mặc định 30–60 giây. Nếu đổi Avatar gặp lỗi không nghiêm trọng, hệ thống vẫn ghi cảnh báo và tiếp tục đăng Reels bình thường.
            </p>
          </div>
        </div>

        {/* Outbound Proxy for all Facebook / Meta API traffic */}
        <div className="space-y-3 rounded-xl border border-sky-500/25 bg-sky-950/15 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-sky-200">
              <input
                type="checkbox"
                checked={proxyEnabled}
                onChange={(e) => setProxyEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-sky-500"
              />
              <Globe className="h-3.5 w-3.5 text-sky-400" />
              Bật Proxy đi ra Internet cho toàn bộ kết nối Facebook / Meta
            </label>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                settingsQuery.data?.proxy_enabled && settingsQuery.data?.proxy_configured
                  ? "border border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : "border border-zinc-700 bg-zinc-900 text-zinc-400"
              }`}
            >
              {settingsQuery.data?.proxy_enabled && settingsQuery.data?.proxy_configured
                ? `Đang dùng Proxy (${settingsQuery.data.proxy_host}:${settingsQuery.data.proxy_port})`
                : "Đang đi thẳng IP máy"}
            </span>
          </div>

          <p className="text-[11px] text-zinc-400">
            Áp dụng cho toàn bộ luồng gọi Meta Graph API: <strong>Đăng Reels, Bình luận đầu tiên, Đổi Avatar, Đồng bộ Analytics, Kiểm tra Token &amp; BM</strong>. Chế độ <strong>Fail-closed</strong>: khi đã bật Proxy, nếu proxy lỗi/hết hạn hệ thống sẽ báo lỗi và <strong>không</strong> tự rớt về IP thật của máy.
          </p>

          {settingsQuery.data?.proxy_configured && settingsQuery.data.proxy_masked && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-[11px] text-zinc-300">
              <span>
                Proxy đã lưu:{" "}
                <code className="rounded bg-zinc-900 px-1.5 py-0.5 text-sky-300">
                  {settingsQuery.data.proxy_masked}
                </code>
              </span>
              <button
                type="button"
                onClick={() => clearProxyMutation.mutate()}
                disabled={clearProxyMutation.isPending}
                className="inline-flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
              >
                <Trash2 className="h-3 w-3" />
                Xóa proxy
              </button>
            </div>
          )}

          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-zinc-300">
              {settingsQuery.data?.proxy_configured
                ? "Nhập chuỗi Proxy mới để thay thế (để trống nếu giữ nguyên Proxy đã lưu)"
                : "Chuỗi cấu hình HTTP Proxy (host:port:user:pass hoặc http://user:pass@host:port)"}
            </label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="text"
                value={proxyRawInput}
                onChange={(e) => setProxyRawInput(e.target.value)}
                placeholder="host:port:username:password (hoặc host:port)"
                autoComplete="off"
                spellCheck={false}
                className="w-full flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 outline-none focus:border-sky-500"
              />
              <button
                type="button"
                onClick={() => testProxyMutation.mutate()}
                disabled={
                  testProxyMutation.isPending ||
                  (!proxyRawInput.trim() && !settingsQuery.data?.proxy_configured)
                }
                className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
              >
                {testProxyMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Wifi className="h-3.5 w-3.5" />
                )}
                Kiểm tra Proxy
              </button>
            </div>
            <p className="text-[11px] text-zinc-500">
              Hỗ trợ dán nhanh dạng <code>host:port:user:pass</code>, <code>host:port</code>, <code>user:pass@host:port</code> hoặc <code>http://user:pass@host:port</code>. Mật khẩu luôn được ẩn khỏi log và giao diện sau khi lưu.
            </p>
          </div>

          {proxyTestResult && (
            <div
              className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
                proxyTestResult.ok
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-rose-500/30 bg-rose-500/10 text-rose-300"
              }`}
            >
              {proxyTestResult.ok ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              )}
              <div className="space-y-0.5">
                <div>{proxyTestResult.message}</div>
                {proxyTestResult.ok && proxyTestResult.proxy_masked && (
                  <div className="text-[11px] text-emerald-400/80">
                    Endpoint: <code>{proxyTestResult.proxy_masked}</code>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Phase 1 Publish Delay, Multi-Token Distribution & #368 Guard */}
        <div className="space-y-4 rounded-xl border border-emerald-500/20 bg-emerald-950/10 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
              <ShieldCheck className="h-4 w-4" />
              Tốc độ an toàn, Chia tải đa Token &amp; Chống khóa oan #368
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setDelayMin("60");
                  setDelayMax("120");
                  setCommentDelayMin("30");
                  setCommentDelayMax("60");
                  setMaxPostsPerHour("8");
                  setTokenDistributionMode("round_robin");
                  setError368Threshold(2);
                }}
                className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-1 text-[11px] font-medium text-emerald-200 hover:bg-emerald-500/20"
              >
                Preset: Siêu an toàn
              </button>
              <button
                type="button"
                onClick={() => {
                  setDelayMin("45");
                  setDelayMax("90");
                  setCommentDelayMin("25");
                  setCommentDelayMax("50");
                  setMaxPostsPerHour("15");
                  setTokenDistributionMode("round_robin");
                  setError368Threshold(2);
                }}
                className="rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
              >
                Preset: An toàn chuẩn (Khuyên dùng)
              </button>
              <button
                type="button"
                onClick={() => {
                  setDelayMin("30");
                  setDelayMax("55");
                  setCommentDelayMin("15");
                  setCommentDelayMax("35");
                  setMaxPostsPerHour("20");
                  setTokenDistributionMode("round_robin");
                  setError368Threshold(2);
                }}
                className="rounded-md border border-amber-500/35 bg-amber-500/10 px-2 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20"
              >
                Preset: Cân bằng (≥2 Token)
              </button>
            </div>
          </div>

          {/* Multi-Token Distribution Strategy */}
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-300">
              <Repeat className="h-3.5 w-3.5 text-emerald-400" />
              Chiến lược phân bổ khi nhiều Token cùng quản lý 1 nhóm Page
            </div>
            <div className="grid gap-2.5 sm:grid-cols-3">
              <button
                type="button"
                onClick={() => setTokenDistributionMode("daily_single_token")}
                className={`rounded-lg border p-3 text-left transition ${
                  tokenDistributionMode === "daily_single_token"
                    ? "border-amber-500 bg-amber-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="flex items-center justify-between gap-1 text-xs font-semibold">
                  <span>1 Token / Ngày (Chỉ back khi lỗi)</span>
                  <span className="shrink-0 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                    Mới · GMT+7
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-zinc-400">
                  Mỗi Token chỉ dùng <strong>1 lượt/ngày (GMT+7)</strong> cho cả đợt, tự xoay sang Token nghỉ lâu nhất ở đợt/ngày kế tiếp. Chỉ back sang Token sống khi lỗi (chạm giới hạn giờ sẽ tự chờ).
                </p>
              </button>
              <button
                type="button"
                onClick={() => setTokenDistributionMode("round_robin")}
                className={`rounded-lg border p-3 text-left transition ${
                  tokenDistributionMode === "round_robin"
                    ? "border-emerald-500 bg-emerald-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="flex items-center justify-between text-xs font-semibold">
                  <span>Chia tải xen kẽ (Round-Robin)</span>
                  <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300">
                    Đa luồng
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-zinc-400">
                  Tự rải đều giữa các Token sống trong cùng đợt và tự nhảy sang Token rảnh khi 1 Token chạm giới hạn giờ.
                </p>
              </button>
              <button
                type="button"
                onClick={() => setTokenDistributionMode("priority_failover")}
                className={`rounded-lg border p-3 text-left transition ${
                  tokenDistributionMode === "priority_failover"
                    ? "border-indigo-500 bg-indigo-500/15 text-white"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                }`}
              >
                <div className="text-xs font-semibold">Ưu tiên Chính → Dự phòng</div>
                <p className="mt-1 text-[11px] text-zinc-400">
                  Dùng Token ưu tiên #1 trước; chỉ chuyển sang Token #2/#3 khi Token chính lỗi hoặc chạm giới hạn giờ.
                </p>
              </button>
            </div>
          </div>

          {/* #368 Page vs Token isolation threshold */}
          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
              Cơ chế xử lý lỗi Meta #368 (Phân biệt lỗi cấp Page vs cấp Token)
            </label>
            <select
              value={error368Threshold}
              onChange={(e) => setError368Threshold(Number(e.target.value) || 2)}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-indigo-500"
            >
              <option value={2}>
                Thông minh (Khuyên dùng) — Xác minh bằng Token dự phòng / Khóa riêng Page lần #1, chỉ khóa Token nếu 2 Page liên tiếp dính #368
              </option>
              <option value={3}>
                Mềm — Chỉ khóa Token nếu 3 Page khác nhau liên tiếp dính #368
              </option>
              <option value={1}>
                Nghiêm ngặt — Gặp #368 lần đầu là khóa ngay toàn bộ Token
              </option>
            </select>
            <p className="text-[11px] text-zinc-500">
              Chế độ <strong>Thông minh</strong> giúp tránh tình huống 1 Page lỗi nội dung/link kéo khóa oan cả Token quản lý 50 Page khác.
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-zinc-300">
                Độ trễ tối thiểu giữa 2 Page (giây)
              </label>
              <input
                type="number"
                min="0"
                max="3600"
                value={delayMin}
                onChange={(e) => setDelayMin(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-zinc-300">
                Độ trễ tối đa giữa 2 Page (giây)
              </label>
              <input
                type="number"
                min="0"
                max="3600"
                value={delayMax}
                onChange={(e) => setDelayMax(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
              <Gauge className="h-3.5 w-3.5 text-sky-400" />
              Giới hạn tối đa số bài / giờ cho mỗi Token (Auto-Wait)
            </label>
            <input
              type="number"
              min="0"
              max="60"
              value={maxPostsPerHour}
              onChange={(e) => setMaxPostsPerHour(e.target.value)}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
            />
            <p className="text-[11px] text-zinc-400">
              Mặc định <strong>8 bài/giờ/Token</strong> (đặt <code>0</code> để tắt). Khi 1 Token đã đăng đủ 8 bài trong 60 phút gần nhất, chiến dịch sẽ <strong>tự động chờ</strong> đến khung giờ tiếp theo rồi đăng tiếp (không bỏ sót Page).
            </p>
          </div>

          <div className="space-y-1.5 rounded-lg border border-rose-500/30 bg-rose-950/15 p-3">
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-rose-200">
              <input
                type="checkbox"
                checked={autoDeleteSuspendedPages}
                onChange={(e) => setAutoDeleteSuspendedPages(e.target.checked)}
                className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-rose-500"
              />
              <Trash2 className="h-3.5 w-3.5 text-rose-400" />
              Tự động xóa Page bị đình chỉ / không truy cập được &amp; chuyển sang Page kế tiếp
            </label>
            <p className="text-[11px] text-zinc-400">
              Mặc định <strong>Bật</strong>. Khi Facebook trả lỗi Page bị đình chỉ/vô hiệu hóa (VD:{" "}
              <code className="rounded bg-rose-500/15 px-1 py-0.5 text-rose-200">
                #190 Page that is not accessible
              </code>
              ), hệ thống <strong>không khóa Token</strong>, tự giải phóng video chưa đăng về kho, xóa sạch Page chết khỏi App (chặn đồng bộ kéo lại), ghi vào <strong>Tab Token → Lịch sử lỗi &amp; Page đã xóa</strong>, và chạy thẳng sang Page tiếp theo.
            </p>
          </div>
        </div>

        {savedNotice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
            <CheckCircle2 className="h-4 w-4" />
            {savedNotice}
          </div>
        )}
        {saveMutation.isError && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            {(saveMutation.error as Error).message}
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => saveMutation.mutate()}
            disabled={saveMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {saveMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            Lưu cài đặt
          </button>
        </div>
      </div>
    </div>
  );
}
