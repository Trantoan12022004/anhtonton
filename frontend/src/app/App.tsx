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
    ready: false,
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
  const [activeNav, setActiveNav] = useState<NavItemId>("system");
  const currentItem = NAV_ITEMS.find((item) => item.id === activeNav)!;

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
                onClick={() => setActiveNav(item.id)}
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

        <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/50 p-3 text-xs text-zinc-400">
          <div className="font-medium text-zinc-300">Electron + FastAPI</div>
          <div className="mt-0.5 text-[11px] text-zinc-500">
            Local-first SQLite &amp; FFmpeg
          </div>
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-6 lg:p-8">
        {activeNav === "system" ? (
          <SystemOverview />
        ) : activeNav === "facebook" ? (
          <FacebookPagesModule />
        ) : activeNav === "analytics" ? (
          <FanpageAnalyticsModule onNavigateToTokens={() => setActiveNav("facebook")} />
        ) : activeNav === "content" ? (
          <ContentWarehouseModule />
        ) : activeNav === "media" ? (
          <MediaStudioModule onOpenContentTab={() => setActiveNav("content")} />
        ) : (
          <div className="flex h-full flex-col items-center justify-center rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/30 p-8 text-center">
            <div className="rounded-xl bg-zinc-900 p-3 text-indigo-400">
              {currentItem.icon}
            </div>
            <h2 className="mt-4 text-lg font-semibold text-white">
              Module {currentItem.label}
            </h2>
            <p className="mt-1 max-w-md text-sm text-zinc-400">
              Tính năng này sẽ được triển khai ở nhánh{" "}
              <code className="rounded bg-zinc-800 px-1.5 py-0.5 text-indigo-300">
                {currentItem.branch}
              </code>{" "}
              theo quy trình feature-branch trong AGENTS.md.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
