import React from "react";
import { motion } from "framer-motion";
import {
  Disc3,
  FileAudio,
  Info,
  Menu,
  Music2,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import type { BackendConnectionState } from "../hooks/useBackendHealth";

export type StudioView = "studio" | "creations" | "instruments" | "about";

interface SidebarProps {
  activeView: StudioView;
  onSelectView: (view: StudioView) => void;
  onOpenSettings: () => void;
  connection: BackendConnectionState;
  creationsCount: number;
  mobileOpen: boolean;
  onToggleMobile: (open: boolean) => void;
}

const NAV_ITEMS: Array<{ id: StudioView; label: string; icon: React.FC<{ className?: string }> }> = [
  { id: "studio", label: "Studio", icon: Sparkles },
  { id: "creations", label: "My Creations", icon: FileAudio },
  { id: "instruments", label: "Instrument Library", icon: Music2 },
  { id: "about", label: "About", icon: Info },
];

export const Sidebar: React.FC<SidebarProps> = ({
  activeView,
  onSelectView,
  onOpenSettings,
  connection,
  creationsCount,
  mobileOpen,
  onToggleMobile,
}) => {
  const statusMeta = {
    connected: {
      dot: "bg-[#E6A94E] shadow-[0_0_12px_#E6A94E]",
      label: "Engine Online",
      sub: connection.health
        ? `v${connection.health.version}${connection.lastConnectedAt ? ` · ${connection.lastConnectedAt}` : ""}`
        : "Connected",
    },
    degraded:
      connection.ready && !connection.ready.ready && connection.ready.checks?.python_engine_reachable === false
        ? {
            dot: "bg-[#C87A42] animate-pulse",
            label: "Audio Engine Down",
            sub: "Spring API online · Python unavailable",
          }
        : {
            dot: "bg-[#C87A42] animate-pulse",
            label: "Reconnecting…",
            sub: connection.errorMessage
              ? connection.errorMessage
              : connection.lastConnectedAt
                ? `Last online ${connection.lastConnectedAt}`
                : "Transient backend issue",
          },
    checking: {
      dot: "bg-[#D5C09C] animate-pulse",
      label: "Connecting…",
      sub: connection.targetLabel,
    },
    offline: {
      dot: "bg-[#8A3F40]",
      label: "Engine Offline",
      sub: connection.errorMessage || "Backend unavailable on :8090",
    },
  }[connection.status];

  const railContent = (
    <div className="flex h-full flex-col justify-between border-r border-[#362C22]/90 bg-[#12100E] px-5 py-6">
      <div>
        <button
          type="button"
          onClick={() => {
            onSelectView("studio");
            onToggleMobile(false);
          }}
          className="group flex w-full items-center gap-3 text-left focus:outline-none"
        >
          <div className="relative flex h-11 w-11 items-center justify-center rounded-full border border-[#E6A94E]/45 bg-[#211C17] shadow-amberGlow">
            <Disc3 className="h-5 w-5 text-[#E6A94E] transition-transform duration-700 group-hover:rotate-180" />
          </div>
          <div>
            <div className="font-display text-2xl font-semibold tracking-wide text-[#F1E5D0]">
              MoodSync <span className="text-[#E6A94E]">AI</span>
            </div>
            <div className="font-mono text-[10px] uppercase tracking-[0.24em] text-[#D5C09C]/75">
              Mastering Studio
            </div>
          </div>
        </button>

        <nav aria-label="Studio navigation" className="mt-10 space-y-1.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeView === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onSelectView(item.id);
                  onToggleMobile(false);
                }}
                className={`relative flex w-full items-center justify-between rounded-md px-3.5 py-2.5 text-sm font-medium transition-colors ${
                  isActive
                    ? "text-[#F1E5D0]"
                    : "text-[#D5C09C]/75 hover:bg-[#191612] hover:text-[#F1E5D0]"
                }`}
              >
                {isActive && (
                  <motion.span
                    layoutId="sidebar-active-pill"
                    transition={{ type: "spring", stiffness: 380, damping: 32 }}
                    className="absolute inset-0 rounded-md border border-[#E6A94E]/35 bg-[#211C17]"
                  />
                )}
                <span className="relative z-10 flex items-center gap-3">
                  <Icon className={`h-4 w-4 ${isActive ? "text-[#E6A94E]" : "text-[#C87A42]/80"}`} />
                  <span>{item.label}</span>
                </span>
                {item.id === "creations" && creationsCount > 0 && (
                  <span className="relative z-10 rounded-full border border-[#362C22] bg-[#0C0B09] px-2 py-0.5 font-mono text-[10px] text-[#E6A94E]">
                    {creationsCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Bottom Controls: Settings + Reliable Backend Status */}
      <div className="space-y-3 border-t border-[#362C22]/80 pt-5">
        <button
          type="button"
          onClick={() => {
            onOpenSettings();
            onToggleMobile(false);
          }}
          className="flex w-full items-center gap-3 rounded-md px-3.5 py-2 text-sm text-[#D5C09C]/80 transition-colors hover:bg-[#191612] hover:text-[#F1E5D0]"
        >
          <SlidersHorizontal className="h-4 w-4 text-[#C87A42]" />
          <span>Settings</span>
        </button>

        <div className="rounded-md border border-[#362C22] bg-[#191612] px-3.5 py-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <span className={`h-2 w-2 rounded-full ${statusMeta.dot}`} />
              <span className="text-xs font-semibold text-[#F1E5D0]">{statusMeta.label}</span>
            </div>
            <button
              type="button"
              onClick={() => void connection.refresh()}
              title="Retry backend connection"
              className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-[#D5C09C]/80 hover:text-[#E6A94E]"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Retry</span>
            </button>
          </div>
          <p className="mt-1.5 truncate font-mono text-[10px] text-[#D5C09C]/75" title={statusMeta.sub}>
            {statusMeta.sub}
          </p>
        </div>
      </div>
    </div>
  );

  return (
    <>
      <header className="sticky top-0 z-40 flex items-center justify-between border-b border-[#362C22] bg-[#12100E]/95 px-4 py-3 backdrop-blur-sm lg:hidden">
        <button
          type="button"
          onClick={() => onSelectView("studio")}
          className="flex items-center gap-2.5"
        >
          <Disc3 className="h-5 w-5 text-[#E6A94E]" />
          <span className="font-display text-xl font-semibold text-[#F1E5D0]">
            MoodSync <span className="text-[#E6A94E]">AI</span>
          </span>
        </button>
        <div className="flex items-center gap-3">
          <span className={`h-2 w-2 rounded-full ${statusMeta.dot}`} title={statusMeta.label} />
          <button
            type="button"
            aria-label="Toggle studio menu"
            onClick={() => onToggleMobile(!mobileOpen)}
            className="rounded-md border border-[#362C22] bg-[#211C17] p-2 text-[#F1E5D0]"
          >
            {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>
      </header>

      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block lg:w-64">
        {railContent}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-black/75" onClick={() => onToggleMobile(false)} />
          <div className="relative z-10 h-full w-72">{railContent}</div>
        </div>
      )}
    </>
  );
};
