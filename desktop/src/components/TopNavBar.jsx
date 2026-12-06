import React, { useState } from "react";
import { ChevronDown, Settings } from "lucide-react";
import { AppLogo, TierAStar } from "./SpaceIcons";

const TABS = [
  { id: "new_scan", label: "Mission Control" },
  { id: "vetting", label: "Vetting Lab" },
  { id: "approved", label: "Discovery Catalog" },
];

export default function TopNavBar({
  activeTab,
  onSelectTab,
  scans,
  activeScan,
  onSelectScan,
  approvedCount,
  backendOnline,
  scanRunning,
}) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <header className="h-[52px] w-full shrink-0 bg-[#0B0D14]/85 backdrop-blur-md border-b border-white/[0.08] px-4 flex items-center justify-between gap-4 select-none z-30">
      {/* Left: Brand Logo + Segmented Tab Switcher */}
      <div className="flex items-center gap-6 min-w-0">
        <AppLogo />

        <nav className="flex items-center p-0.5 rounded-lg bg-white/[0.03] border border-white/[0.08]">
          {TABS.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => onSelectTab(tab.id)}
                className={`relative px-3 py-1 rounded-md text-xs font-medium transition-all duration-150 flex items-center gap-1.5 ${
                  active
                    ? "bg-white/[0.08] text-white border border-white/[0.1] border-t-white/[0.18]"
                    : "text-slate-400 hover:text-slate-200 border border-transparent"
                }`}
              >
                {active && (
                  <span className="w-1.5 h-1.5 rounded-full bg-sky-400" />
                )}
                <span>{tab.label}</span>
                {tab.id === "approved" && approvedCount > 0 && (
                  <span className="ml-0.5 px-1.5 py-px rounded-full bg-emerald-500/15 text-emerald-400 font-mono-num text-[10px]">
                    {approvedCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Right: Active Scan Selector + LIVE Engine Pill + Settings */}
      <div className="flex items-center gap-2.5 shrink-0">
        {/* Scan Session Dropdown */}
        <div className="relative">
          <button
            onClick={() => setMenuOpen((o) => !o)}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.07] border border-white/[0.08] border-t-white/[0.14] text-xs transition-colors"
          >
            <TierAStar className="w-3 h-3 text-sky-400 shrink-0" />
            <span className="font-medium text-slate-100 max-w-[200px] truncate">
              {activeScan?.name}
            </span>
            <span className="font-mono-num text-[11px] text-slate-400 hidden lg:inline">
              ({activeScan?.ra.toFixed(1)}°, {activeScan?.dec >= 0 ? "+" : ""}
              {activeScan?.dec.toFixed(1)}°)
            </span>
            <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
          </button>

          {menuOpen && (
            <div className="absolute right-0 mt-1.5 w-80 rounded-xl bg-[#0B0D14]/95 backdrop-blur-xl border border-white/[0.12] border-t-white/[0.2] py-1.5 z-50">
              <div className="px-3 py-1 text-[10px] font-mono-num uppercase tracking-wider text-slate-500">
                Scan Sessions ({scans.length})
              </div>
              {scans.map((s) => {
                const isSel = s.id === activeScan?.id;
                return (
                  <button
                    key={s.id}
                    onClick={() => {
                      onSelectScan(s.id);
                      setMenuOpen(false);
                    }}
                    className={`w-full text-left px-3 py-2 flex flex-col gap-0.5 transition-colors ${
                      isSel
                        ? "bg-sky-400/10 text-white border-l-2 border-l-sky-400"
                        : "text-slate-300 hover:bg-white/[0.04] border-l-2 border-l-transparent"
                    }`}
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium truncate">{s.name}</span>
                      <span className="inline-flex items-center gap-1 font-mono-num text-[10px] text-sky-400">
                        <TierAStar className="w-2.5 h-2.5" />
                        {s.tierACount} Tier-A
                      </span>
                    </div>
                    <span className="font-mono-num text-[10px] text-slate-500">
                      {s.date} • RA {s.ra.toFixed(1)}°, Dec {s.dec >= 0 ? "+" : ""}
                      {s.dec.toFixed(1)}° • r={s.radius.toFixed(2)}°
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* LIVE • LOCAL ENGINE Status Pill */}
        <div
          className="hidden md:flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-white/[0.03] border border-white/[0.08] font-mono-num text-[10px] tracking-wider"
          title={
            backendOnline
              ? "FastAPI Local Engine Connected (127.0.0.1:8765)"
              : "Offline Demo Cache (Start FastAPI on port 8765 for live queries)"
          }
        >
          <span className="relative flex h-2 w-2">
            {backendOnline && (
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-60" />
            )}
            <span
              className={`relative inline-flex rounded-full h-2 w-2 ${
                scanRunning
                  ? "bg-sky-400"
                  : backendOnline
                  ? "bg-emerald-400"
                  : "bg-slate-500"
              }`}
            />
          </span>
          <span className={backendOnline ? "text-emerald-300" : "text-slate-400"}>
            {scanRunning
              ? "SCAN • ACTIVE"
              : backendOnline
              ? "LIVE • LOCAL ENGINE"
              : "LOCAL • CACHE"}
          </span>
        </div>

        {/* Settings Icon */}
        <button
          onClick={() => onSelectTab("settings")}
          title="Observatory Settings"
          className={`w-8 h-8 rounded-lg flex items-center justify-center border transition-colors ${
            activeTab === "settings"
              ? "bg-white/[0.08] text-sky-400 border-sky-400/40"
              : "bg-white/[0.03] text-slate-400 hover:text-white border-white/[0.08] hover:bg-white/[0.06]"
          }`}
        >
          <Settings className="w-4 h-4" />
        </button>
      </div>
    </header>
  );
}
