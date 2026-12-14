import { useState } from "react";
import {
  Check,
  Clock,
  Copy,
  ExternalLink,
  KeyRound,
  Loader2,
  ShieldCheck,
  X,
} from "lucide-react";
import type { BmConnection } from "../types";

const GRAPH_EXPLORER_URL = "https://developers.facebook.com/tools/explorer/";
const RECOMMENDED_PERMS_LIST =
  "business_management, pages_show_list, pages_manage_metadata, pages_read_engagement, pages_manage_posts, read_insights";

export interface BmConnectionModalSubmitPayload {
  name?: string | null;
  access_token: string;
  business_id?: string | null;
  exchange_long_lived?: boolean;
  fb_app_id?: string | null;
  app_secret?: string | null;
}

interface AddBmConnectionModalProps {
  /** When provided, switches modal into 1-click "Cập nhật Token BM" mode */
  existingConnection?: BmConnection | null;
  isSubmitting: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: BmConnectionModalSubmitPayload) => void;
}

function normalizeBusinessIdInput(raw: string): string {
  const match = raw.match(/[?&#]business_id=(\d+)/i);
  if (match?.[1]) {
    return match[1];
  }
  return raw;
}

export function AddBmConnectionModal({
  existingConnection = null,
  isSubmitting,
  error,
  onClose,
  onSubmit,
}: AddBmConnectionModalProps) {
  const isUpdateMode = Boolean(existingConnection);
  const [name, setName] = useState(existingConnection?.name ?? "");
  const [businessId, setBusinessId] = useState(existingConnection?.business_id ?? "");
  const [accessToken, setAccessToken] = useState("");
  const [exchangeLongLived, setExchangeLongLived] = useState(false);
  const [fbAppId, setFbAppId] = useState("");
  const [appSecret, setAppSecret] = useState("");
  const [copiedPerms, setCopiedPerms] = useState(false);

  const openGraphExplorer = () => {
    if (window.desktopApi?.openInAppBrowser) {
      void window.desktopApi.openInAppBrowser(GRAPH_EXPLORER_URL, {
        title: "Meta Graph API Explorer — Lấy User Access Token Quản trị viên BM",
        width: 1180,
        height: 820,
      });
    } else {
      window.open(GRAPH_EXPLORER_URL, "_blank", "noopener,noreferrer");
    }
  };

  const handleCopyPerms = async () => {
    try {
      await navigator.clipboard.writeText(RECOMMENDED_PERMS_LIST);
      setCopiedPerms(true);
      setTimeout(() => setCopiedPerms(false), 2000);
    } catch {
      // ignore clipboard errors
    }
  };

  const canSubmit =
    !isSubmitting &&
    accessToken.trim().length >= 10 &&
    (!exchangeLongLived || (fbAppId.trim().length >= 4 && (isUpdateMode || appSecret.trim().length >= 8)));

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    onSubmit({
      name: name.trim() || null,
      access_token: accessToken.trim(),
      business_id: isUpdateMode
        ? existingConnection?.business_id ?? null
        : normalizeBusinessIdInput(businessId).trim() || null,
      exchange_long_lived: exchangeLongLived,
      fb_app_id: exchangeLongLived ? fbAppId.trim() || null : null,
      app_secret: exchangeLongLived ? appSecret.trim() || null : null,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {isUpdateMode ? (
              <KeyRound className="h-5 w-5 text-sky-400" />
            ) : (
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
            )}
            <h2 className="text-base font-semibold text-white">
              {isUpdateMode
                ? `Cập nhật Token BM: ${existingConnection?.name}`
                : "Kết nối Business Manager (Quản trị viên BM / Cách 2)"}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <p className="mt-1.5 text-xs text-zinc-400">
          {isUpdateMode ? (
            <>
              Dán <strong>User Access Token</strong> của nick Facebook Quản trị viên BM (hoặc Admin System User Token) mới để làm mới phiên. Toàn bộ danh sách Page BM, Page đã loại cục bộ và App Secret đã lưu được <strong>giữ nguyên 100%</strong>.
            </>
          ) : (
            <>
              Hỗ trợ cả <strong>User Access Token của nick Facebook Quản trị viên BM (Cách 2 — không phải chờ 7 ngày)</strong> lẫn <strong>Admin System User Token</strong>.
            </>
          )}
        </p>

        {/* Quick In-App Graph API Explorer Guide */}
        <div className="mt-3 space-y-2 rounded-xl border border-sky-500/30 bg-sky-500/10 p-3 text-xs text-sky-100">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-sky-200">
              Cách lấy User Access Token Quản trị viên BM trong 15 giây:
            </span>
            <button
              type="button"
              onClick={openGraphExplorer}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-sky-500"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              Mở Graph API Explorer (trong app)
            </button>
          </div>
          <ol className="list-decimal space-y-1 pl-4 text-[11px] text-sky-100/90">
            <li>Chọn <strong>Meta App</strong> thuộc BM ở mục <em>Meta App</em> → mục <em>User or Page</em> chọn <strong>User Token</strong>.</li>
            <li>
              Thêm các quyền dưới đây rồi bấm <strong>Generate Access Token</strong> và copy dán vào ô bên dưới:
            </li>
          </ol>
          <div className="flex items-center justify-between gap-2 rounded-lg bg-black/35 px-2.5 py-1.5 font-mono text-[10px] text-emerald-200">
            <span className="truncate">{RECOMMENDED_PERMS_LIST}</span>
            <button
              type="button"
              onClick={() => void handleCopyPerms()}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-white/15 bg-white/5 px-2 py-0.5 text-[10px] text-white hover:bg-white/15"
            >
              {copiedPerms ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
              {copiedPerms ? "Đã copy" : "Copy quyền"}
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Tên gợi nhớ BM (tùy chọn)
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="VD: BM DRAMA 1"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-300">
                Business ID {isUpdateMode ? "(cố định)" : "(hoặc dán link URL Business Settings)"}
              </label>
              <input
                type="text"
                disabled={isUpdateMode}
                value={businessId}
                onChange={(e) => setBusinessId(normalizeBusinessIdInput(e.target.value))}
                placeholder="VD: 123456789012345"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-sm text-white placeholder-zinc-500 disabled:opacity-60 focus:border-emerald-500 focus:outline-none"
              />
              {!isUpdateMode && (
                <p className="mt-1 text-[11px] text-zinc-400">
                  Để trống nếu nick chỉ có 1 BM, hoặc dán số sau <code className="text-zinc-300">?business_id=...</code>.
                </p>
              )}
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              User Access Token Quản trị viên BM (hoặc Admin System User Token) *
            </label>
            <textarea
              rows={3}
              required
              value={accessToken}
              onChange={(e) => setAccessToken(e.target.value)}
              placeholder="Dán Token (EAA...) vào đây..."
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>

          {/* Optional 60-day Long-Lived User Token exchange */}
          <div className="space-y-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3">
            <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-zinc-200">
              <input
                type="checkbox"
                checked={exchangeLongLived}
                onChange={(e) => setExchangeLongLived(e.target.checked)}
                className="accent-emerald-500"
              />
              <Clock className="h-3.5 w-3.5 text-emerald-400" />
              <span>Tự động đổi User Token 1–2 giờ sang Token 60 ngày (tùy chọn)</span>
            </label>
            {exchangeLongLived && (
              <div className="grid gap-2.5 pt-1 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">Meta App ID *</label>
                  <input
                    type="text"
                    value={fbAppId}
                    onChange={(e) => setFbAppId(e.target.value)}
                    placeholder="App ID dùng ở Graph Explorer"
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-zinc-400">
                    App Secret {isUpdateMode ? "(để trống nếu đã lưu)" : "*"}
                  </label>
                  <input
                    type="password"
                    value={appSecret}
                    onChange={(e) => setAppSecret(e.target.value)}
                    placeholder="App Secret (Settings → Basic)"
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>
            )}
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={!canSubmit}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {isSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {isSubmitting
                ? isUpdateMode
                  ? "Đang cập nhật Token BM..."
                  : "Đang xác thực & quét BM..."
                : isUpdateMode
                  ? "Cập nhật Token BM"
                  : "Kết nối & Quét BM"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
