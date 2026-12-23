import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, Globe, ListChecks, Send, Sliders, Trophy } from "lucide-react";
import { fetchAutoPostSettings } from "./api";
import { AutoPostComposerPanel } from "./components/AutoPostComposerPanel";
import { AutoPostSettingsPanel } from "./components/AutoPostSettingsPanel";
import { BulkTopViewRepostModal } from "./components/BulkTopViewRepostModal";
import { CampaignsPanel } from "./components/CampaignsPanel";
import { RepostPagesPanel } from "./components/RepostPagesPanel";
import { TopViewRepostModal } from "./components/TopViewRepostModal";
import type { RepostSortMode } from "./types";

type AutoPostSubTab = "compose" | "repost" | "campaigns" | "settings";

interface AutoPostModuleProps {
  initialTab?: AutoPostSubTab;
  initialHighlightCampaignId?: number | null;
}

export function AutoPostModule({
  initialTab = "compose",
  initialHighlightCampaignId = null,
}: AutoPostModuleProps) {
  const [subTab, setSubTab] = useState<AutoPostSubTab>(initialTab);
  const [highlightCampaignId, setHighlightCampaignId] = useState<number | null>(
    initialHighlightCampaignId,
  );
  const settingsQuery = useQuery({
    queryKey: ["autopost-settings"],
    queryFn: fetchAutoPostSettings,
    staleTime: 15_000,
  });

  const [repostModal, setRepostModal] = useState<{
    pageId: number;
    pageName: string;
    sortMode?: RepostSortMode;
    initialReelId?: number | null;
    initialContentItem?: {
      id: number;
      title: string;
      caption: string;
      first_chapter_url: string;
      video_path: string;
      posted_count: number;
    } | null;
  } | null>(null);

  const [bulkRepostModal, setBulkRepostModal] = useState<{
    selectionMode: RepostSortMode;
    pageGroupId?: number | null;
  } | null>(null);

  const handlePublished = (campaignId: number) => {
    setHighlightCampaignId(campaignId);
    setSubTab("campaigns");
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600/20 text-indigo-400">
            <CalendarClock className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-white">Auto Post Reels</h1>
            <p className="text-xs text-zinc-400">
              Đăng Facebook Reels tự động · 1 Video = 1 Page · Comment Link Chương 1 · Nghỉ 5h/Page · Đăng lại Top View.
            </p>
          </div>
        </div>

        {settingsQuery.data?.proxy_enabled && settingsQuery.data?.proxy_configured && (
          <button
            type="button"
            onClick={() => setSubTab("settings")}
            title="Đang bật Proxy đi ra Internet cho toàn bộ luồng Facebook / Meta — bấm để xem cài đặt"
            className="inline-flex items-center gap-1.5 rounded-full border border-sky-500/40 bg-sky-500/15 px-3 py-1 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
          >
            <Globe className="h-3.5 w-3.5 text-sky-400" />
            Proxy ON: {settingsQuery.data.proxy_host}:{settingsQuery.data.proxy_port}
          </button>
        )}
      </div>

      {/* Sub-navigation */}
      <div className="flex flex-wrap gap-1.5 border-b border-zinc-800 pb-3">
        {[
          { id: "compose" as const, label: "Đăng mới (1-1)", icon: <Send className="h-3.5 w-3.5" /> },
          {
            id: "repost" as const,
            label: "Đăng lại & Top View",
            icon: <Trophy className="h-3.5 w-3.5" />,
          },
          {
            id: "campaigns" as const,
            label: "Chiến dịch & Tiến độ",
            icon: <ListChecks className="h-3.5 w-3.5" />,
          },
          { id: "settings" as const, label: "Cài đặt", icon: <Sliders className="h-3.5 w-3.5" /> },
        ].map((tab) => {
          const active = subTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setSubTab(tab.id)}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-medium transition ${
                active
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "bg-zinc-900/70 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
              }`}
            >
              {tab.icon}
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* Active Panel */}
      {subTab === "compose" ? (
        <AutoPostComposerPanel onCampaignCreated={handlePublished} />
      ) : subTab === "repost" ? (
        <RepostPagesPanel
          onOpenTopViewModal={(pageId, pageName, sortMode) =>
            setRepostModal({ pageId, pageName, sortMode })
          }
          onOpenBulkRepostModal={(opts) => setBulkRepostModal(opts)}
          onOpenDirectContentRepost={(pageId, pageName, item) =>
            setRepostModal({ pageId, pageName, initialContentItem: item })
          }
        />
      ) : subTab === "campaigns" ? (
        <CampaignsPanel highlightCampaignId={highlightCampaignId} />
      ) : (
        <AutoPostSettingsPanel />
      )}

      {/* Modal */}
      {repostModal && (
        <TopViewRepostModal
          pageId={repostModal.pageId}
          pageName={repostModal.pageName}
          initialSortMode={repostModal.sortMode}
          initialReelId={repostModal.initialReelId}
          initialContentItem={repostModal.initialContentItem}
          onClose={() => setRepostModal(null)}
          onPublished={handlePublished}
        />
      )}

      {bulkRepostModal && (
        <BulkTopViewRepostModal
          initialSelectionMode={bulkRepostModal.selectionMode}
          initialPageGroupId={bulkRepostModal.pageGroupId}
          onClose={() => setBulkRepostModal(null)}
          onPublished={handlePublished}
        />
      )}
    </div>
  );
}

export { TopViewRepostModal } from "./components/TopViewRepostModal";
export { BulkTopViewRepostModal } from "./components/BulkTopViewRepostModal";
