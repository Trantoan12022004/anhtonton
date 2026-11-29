import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, Loader2, MessageSquareText, Save, Sliders, Trophy } from "lucide-react";
import { fetchAutoPostSettings, updateAutoPostSettings } from "../api";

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
  const [delayMin, setDelayMin] = useState<string>("20");
  const [delayMax, setDelayMax] = useState<string>("45");
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    const s = settingsQuery.data;
    if (!s) return;
    setCooldownHours(String(s.default_cooldown_hours));
    setTopViewsLimit(String(s.default_top_views_limit));
    setCommentEnabled(s.default_comment_enabled);
    setCommentPrefix(s.default_comment_prefix);
    setDelayMin(String(s.delay_min_seconds));
    setDelayMax(String(s.delay_max_seconds));
  }, [settingsQuery.data]);

  const saveMutation = useMutation({
    mutationFn: () =>
      updateAutoPostSettings({
        default_cooldown_hours: Math.max(0, Number(cooldownHours) || 0),
        default_top_views_limit: Math.max(1, Math.min(50, Number(topViewsLimit) || 3)),
        default_comment_enabled: commentEnabled,
        default_comment_prefix: commentPrefix.trim() || "FULL STORY",
        delay_min_seconds: Math.max(0, Number(delayMin) || 0),
        delay_max_seconds: Math.max(0, Number(delayMax) || 0),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["autopost-settings"] });
      setSavedNotice("Đã lưu cài đặt Auto Post thành công!");
      setTimeout(() => setSavedNotice(null), 3500);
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
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5 space-y-5">
        <div className="flex items-center gap-2.5 border-b border-zinc-800 pb-3.5">
          <Sliders className="h-4 w-4 text-indigo-400" />
          <div>
            <h3 className="text-sm font-semibold text-white">Cấu hình mặc định Auto Post Reels</h3>
            <p className="text-xs text-zinc-400">
              Áp dụng làm giá trị mặc định cho mọi chiến dịch mới và Popup Đăng lại Top View.
            </p>
          </div>
        </div>

        {/* 5h Page Cooldown */}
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

        {/* First Comment */}
        <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/60 p-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-zinc-200">
            <input
              type="checkbox"
              checked={commentEnabled}
              onChange={(e) => setCommentEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-700 bg-zinc-900 accent-indigo-500"
            />
            <MessageSquareText className="h-3.5 w-3.5 text-emerald-400" />
            Tự động đăng bình luận đầu tiên kèm Link Chương 1 sau khi lên Reels
          </label>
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
        </div>

        {/* Jitter Delay */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-zinc-300">
              Độ trễ tối thiểu giữa 2 Page (giây)
            </label>
            <input
              type="number"
              min="0"
              max="600"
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
              max="600"
              value={delayMax}
              onChange={(e) => setDelayMax(e.target.value)}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-indigo-500"
            />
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
