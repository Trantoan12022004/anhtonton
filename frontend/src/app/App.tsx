import { useState } from "react";
import {
  BarChart3,
  CalendarClock,
  Clapperboard,
  Film,
  Flag,
  KeyRound,
  Layers,
  Loader2,
  Lock,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { APP_BRAND_NAME, APP_SUBTITLE } from "../shared/brand";
import { SystemOverview } from "../features/system";
import { FacebookPagesModule } from "../features/facebook";
import { FanpageAnalyticsModule } from "../features/analytics";
import { ContentWarehouseModule } from "../features/content";
import { MediaStudioModule } from "../features/media";
import { IssuesCenterModule } from "../features/issues";
import { LicenseModule } from "../features/license";
import { useLicenseGate } from "../features/license/useLicenseGate";
import { AutoPostModule, BulkTopViewRepostModal, TopViewRepostModal } from "../features/autopost";
import { useAppUpdater } from "../features/updater/useAppUpdater";
import { UpdateNotificationBanner } from "../features/updater/components/UpdateNotificationBanner";
import { UpdateSidebarFooter } from "../features/updater/components/UpdateSidebarFooter";

type NavItemId =
  | "analytics"
  | "facebook"
  | "content"
  | "autopost"
  | "media"
  | "issues"
  | "system"
  | "license";

interface NavItem {
  id: NavItemId;
  label: string;
  icon: React.ReactNode;
}

const NAV_ITEMS: NavItem[] = [
  {
    id: "analytics",
    label: "Fanpage Analytics",
    icon: <BarChart3 className="h-4 w-4" />,
  },
  {
    id: "facebook",
    label: "Token",
    icon: <KeyRound className="h-4 w-4" />,
  },
  {
    id: "content",
    label: "Content",
    icon: <Clapperboard className="h-4 w-4" />,
  },
  {
    id: "autopost",
    label: "Auto Post",
    icon: <CalendarClock className="h-4 w-4" />,
  },
  {
    id: "media",
    label: "Media Studio",
    icon: <Film className="h-4 w-4" />,
  },
  {
    id: "issues",
    label: "Báo lỗi",
    icon: <Flag className="h-4 w-4" />,
  },
  {
    id: "system",
    label: "Cài đặt",
    icon: <Settings className="h-4 w-4" />,
  },
  {
    id: "license",
    label: "Bản quyền",
    icon: <ShieldCheck className="h-4 w-4" />,
  },
];

// Chế độ Lite mặc định chỉ hiển thị Content, Media Studio & Bản quyền.
// Khi máy kích hoạt gói Studio và được bật chế độ Full từ Web Admin -> mở đủ 8 tab Bản Full.
const LITE_NAV_IDS: readonly NavItemId[] = ["content", "media", "license"];
const FULL_NAV_IDS: readonly NavItemId[] = [
  "analytics",
  "facebook",
  "content",
  "autopost",
  "media",
  "issues",
  "system",
  "license",
];
const DEFAULT_NAV_ID: NavItemId = "content";

export function App() {
  const updater = useAppUpdater();
  const license = useLicenseGate();
  const [activeNav, setActiveNav] = useState<NavItemId>(DEFAULT_NAV_ID);
  const visibleNavIds = license.hasFullFeatures ? FULL_NAV_IDS : LITE_NAV_IDS;
  const visibleNavItems = NAV_ITEMS.filter((item) => visibleNavIds.includes(item.id));
  const isTabVisible = (id: NavItemId) => visibleNavIds.includes(id);
  const effectiveNav: NavItemId = !license.isUnlocked
    ? "license"
    : visibleNavIds.includes(activeNav)
      ? activeNav
      : DEFAULT_NAV_ID;
  const [autopostInitialTab, setAutopostInitialTab] = useState<"compose" | "campaigns">("compose");
  const [autopostHighlightId, setAutopostHighlightId] = useState<number | null>(null);
  const [globalRepostModal, setGlobalRepostModal] = useState<{
    pageId: number;
    pageName: string;
    sortMode?: "top_views" | "latest";
    initialReelId?: number | null;
  } | null>(null);
  const [bulkTopViewModal, setBulkTopViewModal] = useState<{
    selectionMode?: "top_views" | "latest";
    pageIds?: number[];
    pageGroupId?: number | null;
  } | null>(null);

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-zinc-950 text-zinc-100">
      <aside className="flex w-64 shrink-0 flex-col border-r border-zinc-800/80 bg-zinc-950 p-4">
        <div className="flex items-center gap-2.5 px-2 py-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
            <Layers className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-1.5">
              <span className="text-sm font-semibold text-white">{APP_BRAND_NAME}</span>
              {license.isUnlocked && (
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide ${
                    license.hasFullFeatures
                      ? "bg-fuchsia-500/20 text-fuchsia-300 border border-fuchsia-500/40"
                      : "bg-zinc-800 text-zinc-400 border border-zinc-700"
                  }`}
                >
                  {license.hasFullFeatures ? "Full" : "Lite"}
                </span>
              )}
            </div>
            <div className="text-[11px] text-zinc-500">
              {license.hasFullFeatures ? "Studio · Full Features" : APP_SUBTITLE}
            </div>
          </div>
        </div>

        <nav className="mt-6 flex-1 space-y-1">
          {visibleNavItems.map((item) => {
            const lockedTab = !license.isUnlocked && item.id !== "license";
            const selected = item.id === effectiveNav;
            const daysLeft = license.statusData?.days_remaining ?? null;
            const licStatus = license.statusData?.status ?? "unlicensed";
            return (
              <button
                key={item.id}
                type="button"
                disabled={lockedTab}
                title={lockedTab ? "Cần kích hoạt bản quyền để sử dụng" : undefined}
                onClick={() => {
                  if (lockedTab) return;
                  if (item.id === "autopost") {
                    setAutopostInitialTab("compose");
                    setAutopostHighlightId(null);
                  }
                  setActiveNav(item.id);
                }}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm transition ${
                  lockedTab
                    ? "cursor-not-allowed text-zinc-600 opacity-60"
                    : selected
                      ? "bg-indigo-600/15 font-medium text-indigo-300"
                      : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  {item.icon}
                  <span>{item.label}</span>
                </span>
                {lockedTab ? (
                  <Lock className="h-3.5 w-3.5 text-zinc-600" />
                ) : item.id === "license" && license.statusData ? (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      license.isUnlocked
                        ? daysLeft != null && daysLeft <= 3
                          ? "bg-amber-500/20 text-amber-300"
                          : "bg-emerald-500/20 text-emerald-300"
                        : licStatus === "pending"
                          ? "bg-sky-500/20 text-sky-300"
                          : "bg-rose-500/20 text-rose-300"
                    }`}
                  >
                    {license.isUnlocked
                      ? daysLeft != null
                        ? `${daysLeft}d`
                        : "OK"
                      : licStatus === "pending"
                        ? "Chờ duyệt"
                        : "Khóa"}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <div className="space-y-2.5">
          <UpdateSidebarFooter
            status={updater.status}
            onCheck={updater.checkForUpdates}
            onDownload={updater.downloadUpdate}
            onQuitAndInstall={updater.quitAndInstall}
          />
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-6 lg:p-8">
        {license.isInitialLoading ? (
          <div className="flex h-full min-h-[320px] flex-col items-center justify-center gap-3 text-zinc-400">
            <Loader2 className="h-7 w-7 animate-spin text-indigo-400" />
            <div className="text-sm font-medium text-zinc-200">
              Đang kiểm tra trạng thái bản quyền...
            </div>
          </div>
        ) : effectiveNav === "license" ? (
          <LicenseModule
            statusData={license.statusData}
            isRefreshing={license.isRefreshing}
            loadError={license.error}
            onRefresh={license.refreshStatus}
            onStatusUpdated={license.setLicenseData}
            onOpenContentTab={
              license.isUnlocked && isTabVisible("content")
                ? () => setActiveNav("content")
                : undefined
            }
            onOpenMediaTab={
              license.isUnlocked && isTabVisible("media")
                ? () => setActiveNav("media")
                : undefined
            }
          />
        ) : effectiveNav === "system" ? (
          <SystemOverview updater={updater} />
        ) : effectiveNav === "facebook" ? (
          <FacebookPagesModule />
        ) : effectiveNav === "analytics" ? (
          <FanpageAnalyticsModule
            onNavigateToTokens={() => setActiveNav("facebook")}
            onOpenTopViewRepost={(pageId, pageName, sortMode) =>
              setGlobalRepostModal({ pageId, pageName, sortMode, initialReelId: null })
            }
            onRepostReel={(pageId, pageName, reelId) =>
              setGlobalRepostModal({ pageId, pageName, initialReelId: reelId })
            }
            onOpenBulkTopViewRepost={(opts) => setBulkTopViewModal(opts ?? {})}
          />
        ) : effectiveNav === "content" ? (
          <ContentWarehouseModule />
        ) : effectiveNav === "autopost" ? (
          <AutoPostModule
            key={`${autopostInitialTab}-${autopostHighlightId ?? "none"}`}
            initialTab={autopostInitialTab}
            initialHighlightCampaignId={autopostHighlightId}
          />
        ) : effectiveNav === "issues" ? (
          <IssuesCenterModule />
        ) : (
          <MediaStudioModule
            hasFullFeatures={license.hasFullFeatures}
            onOpenContentTab={isTabVisible("content") ? () => setActiveNav("content") : undefined}
            onOpenSettingsTab={isTabVisible("system") ? () => setActiveNav("system") : undefined}
            onOpenIssuesTab={isTabVisible("issues") ? () => setActiveNav("issues") : undefined}
            onOpenLicenseTab={isTabVisible("license") ? () => setActiveNav("license") : undefined}
          />
        )}
      </main>

      <UpdateNotificationBanner
        status={updater.status}
        onDownload={updater.downloadUpdate}
        onQuitAndInstall={updater.quitAndInstall}
        onRetryCheck={updater.checkForUpdates}
      />

      {globalRepostModal && (
        <TopViewRepostModal
          pageId={globalRepostModal.pageId}
          pageName={globalRepostModal.pageName}
          initialSortMode={globalRepostModal.sortMode}
          initialReelId={globalRepostModal.initialReelId}
          onClose={() => setGlobalRepostModal(null)}
          onPublished={(campaignId) => {
            setGlobalRepostModal(null);
            setAutopostHighlightId(campaignId);
            setAutopostInitialTab("campaigns");
            setActiveNav("autopost");
          }}
        />
      )}

      {bulkTopViewModal && (
        <BulkTopViewRepostModal
          initialSelectionMode={bulkTopViewModal.selectionMode}
          initialPageIds={bulkTopViewModal.pageIds}
          initialPageGroupId={bulkTopViewModal.pageGroupId}
          onClose={() => setBulkTopViewModal(null)}
          onPublished={(campaignId) => {
            setBulkTopViewModal(null);
            setAutopostHighlightId(campaignId);
            setAutopostInitialTab("campaigns");
            setActiveNav("autopost");
          }}
        />
      )}
    </div>
  );
}
