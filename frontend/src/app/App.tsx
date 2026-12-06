import { useState } from "react";
import {
  BarChart3,
  CalendarClock,
  Clapperboard,
  Film,
  Flag,
  KeyRound,
  Layers,
  Settings,
} from "lucide-react";
import { APP_BRAND_NAME, APP_SUBTITLE } from "../shared/brand";
import { SystemOverview } from "../features/system";
import { FacebookPagesModule } from "../features/facebook";
import { FanpageAnalyticsModule } from "../features/analytics";
import { ContentWarehouseModule } from "../features/content";
import { MediaStudioModule } from "../features/media";
import { IssuesCenterModule } from "../features/issues";
import { AutoPostModule, BulkTopViewRepostModal, TopViewRepostModal } from "../features/autopost";
import { useAppUpdater } from "../features/updater/useAppUpdater";
import { UpdateNotificationBanner } from "../features/updater/components/UpdateNotificationBanner";
import { UpdateSidebarFooter } from "../features/updater/components/UpdateSidebarFooter";

type NavItemId = "analytics" | "facebook" | "content" | "autopost" | "media" | "issues" | "system";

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
];

// Bản Lite chỉ hiển thị Content & Media Studio trên UI.
// Toàn bộ logic/module của các tab khác vẫn giữ nguyên; muốn mở lại tab nào chỉ cần thêm id vào mảng này.
const VISIBLE_NAV_IDS: readonly NavItemId[] = ["content", "media"];
const VISIBLE_NAV_ITEMS = NAV_ITEMS.filter((item) => VISIBLE_NAV_IDS.includes(item.id));
const DEFAULT_NAV_ID: NavItemId = VISIBLE_NAV_ITEMS[0]?.id ?? "content";

export function App() {
  const updater = useAppUpdater();
  const [activeNav, setActiveNav] = useState<NavItemId>(DEFAULT_NAV_ID);
  const isTabVisible = (id: NavItemId) => VISIBLE_NAV_IDS.includes(id);
  const [autopostInitialTab, setAutopostInitialTab] = useState<"compose" | "campaigns">("compose");
  const [autopostHighlightId, setAutopostHighlightId] = useState<number | null>(null);
  const [globalRepostModal, setGlobalRepostModal] = useState<{
    pageId: number;
    pageName: string;
    initialReelId?: number | null;
  } | null>(null);
  const [bulkTopViewModal, setBulkTopViewModal] = useState<{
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
            <div className="text-sm font-semibold text-white">{APP_BRAND_NAME}</div>
            <div className="text-[11px] text-zinc-500">{APP_SUBTITLE}</div>
          </div>
        </div>

        <nav className="mt-6 flex-1 space-y-1">
          {VISIBLE_NAV_ITEMS.map((item) => {
            const selected = item.id === activeNav;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  if (item.id === "autopost") {
                    setAutopostInitialTab("compose");
                    setAutopostHighlightId(null);
                  }
                  setActiveNav(item.id);
                }}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm transition ${
                  selected
                    ? "bg-indigo-600/15 font-medium text-indigo-300"
                    : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  {item.icon}
                  <span>{item.label}</span>
                </span>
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
        {activeNav === "system" ? (
          <SystemOverview updater={updater} />
        ) : activeNav === "facebook" ? (
          <FacebookPagesModule />
        ) : activeNav === "analytics" ? (
          <FanpageAnalyticsModule
            onNavigateToTokens={() => setActiveNav("facebook")}
            onOpenTopViewRepost={(pageId, pageName) =>
              setGlobalRepostModal({ pageId, pageName, initialReelId: null })
            }
            onRepostReel={(pageId, pageName, reelId) =>
              setGlobalRepostModal({ pageId, pageName, initialReelId: reelId })
            }
            onOpenBulkTopViewRepost={(opts) => setBulkTopViewModal(opts ?? {})}
          />
        ) : activeNav === "content" ? (
          <ContentWarehouseModule />
        ) : activeNav === "autopost" ? (
          <AutoPostModule
            key={`${autopostInitialTab}-${autopostHighlightId ?? "none"}`}
            initialTab={autopostInitialTab}
            initialHighlightCampaignId={autopostHighlightId}
          />
        ) : activeNav === "issues" ? (
          <IssuesCenterModule />
        ) : (
          <MediaStudioModule
            onOpenContentTab={isTabVisible("content") ? () => setActiveNav("content") : undefined}
            onOpenSettingsTab={isTabVisible("system") ? () => setActiveNav("system") : undefined}
            onOpenIssuesTab={isTabVisible("issues") ? () => setActiveNav("issues") : undefined}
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
