import { useState } from "react";
import {
  Activity,
  BarChart3,
  CalendarClock,
  Clapperboard,
  Film,
  KeyRound,
  Layers,
} from "lucide-react";
import { SystemOverview } from "../features/system";
import { FacebookPagesModule } from "../features/facebook";
import { FanpageAnalyticsModule } from "../features/analytics";
import { ContentWarehouseModule } from "../features/content";
import { MediaStudioModule } from "../features/media";
import { AutoPostModule, BulkTopViewRepostModal, TopViewRepostModal } from "../features/autopost";
import { SyncSidebarCard } from "../features/sync/components/SyncSidebarCard";
import { useAppUpdater } from "../features/updater/useAppUpdater";
import { UpdateNotificationBanner } from "../features/updater/components/UpdateNotificationBanner";
import { UpdateSidebarFooter } from "../features/updater/components/UpdateSidebarFooter";

type NavItemId = "system" | "facebook" | "analytics" | "content" | "autopost" | "media";

interface NavItem {
  id: NavItemId;
  label: string;
  branch: string;
  icon: React.ReactNode;
  ready: boolean;
}

const NAV_ITEMS: NavItem[] = [
  {
    id: "system",
    label: "System & Health",
    branch: "feat/project-init",
    icon: <Activity className="h-4 w-4" />,
    ready: true,
  },
  {
    id: "facebook",
    label: "Token",
    branch: "feat/fb-pages-auth",
    icon: <KeyRound className="h-4 w-4" />,
    ready: true,
  },
  {
    id: "analytics",
    label: "Fanpage Analytics",
    branch: "feat/fanpage-analytics",
    icon: <BarChart3 className="h-4 w-4" />,
    ready: true,
  },
  {
    id: "content",
    label: "Content",
    branch: "feat/content-warehouse",
    icon: <Clapperboard className="h-4 w-4" />,
    ready: true,
  },
  {
    id: "autopost",
    label: "Auto Post",
    branch: "feat/auto-post",
    icon: <CalendarClock className="h-4 w-4" />,
    ready: true,
  },
  {
    id: "media",
    label: "Media Studio",
    branch: "feat/media-studio",
    icon: <Film className="h-4 w-4" />,
    ready: true,
  },
];

export function App() {
  const updater = useAppUpdater();
  const [activeNav, setActiveNav] = useState<NavItemId>("system");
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
            <div className="text-sm font-semibold text-white">Anhtonton Studio</div>
            <div className="text-[11px] text-zinc-500">Windows Desktop · Local</div>
          </div>
        </div>

        <nav className="mt-6 flex-1 space-y-1">
          {NAV_ITEMS.map((item) => {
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
                {!item.ready && (
                  <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-500">
                    Soon
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="space-y-2.5">
          <SyncSidebarCard />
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
          <SystemOverview />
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
        ) : (
          <MediaStudioModule onOpenContentTab={() => setActiveNav("content")} />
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
