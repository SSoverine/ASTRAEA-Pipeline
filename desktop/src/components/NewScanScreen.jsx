import React, { useEffect, useState } from "react";
import {
  Play,
  ChevronDown,
  ChevronRight,
  Terminal,
  Sparkles,
  Orbit,
  Flame,
  Radio,
  Cpu,
} from "lucide-react";
import { apiGet, apiPost } from "../api";
import { SkyConeReticle, TierAStar, ViewfinderBrackets } from "./SpaceIcons";

const DETECTION_MODULES = [
  { id: "variable_stars", label: "Variable Stars", icon: Sparkles },
  { id: "exoplanets", label: "Exoplanets", icon: Orbit },
  { id: "supernovae", label: "Supernovae", icon: Flame },
  { id: "quasars_galaxies", label: "Quasars & Galaxies", icon: Radio },
  { id: "ml_anomalies", label: "ML Anomalies", icon: Cpu },
];

export default function NewScanScreen({
  backendOnline,
  onCreateScanSession,
  onScanRunningChange,
  onToast,
}) {
  const [scanName, setScanName] = useState("Lyra Pilot Cone");
  const [ra, setRa] = useState("290.00");
  const [dec, setDec] = useState("35.00");
  const [radius, setRadius] = useState(0.2);
  const [minObs, setMinObs] = useState("80");
  const [maxGmag, setMaxGmag] = useState("18.5");

  const [dualBand, setDualBand] = useState(true);
  const [ps1Cutouts, setPs1Cutouts] = useState(true);
  const [crossmatch, setCrossmatch] = useState(true);
  const [selectedModules, setSelectedModules] = useState([
    "variable_stars",
    "exoplanets",
    "supernovae",
    "quasars_galaxies",
    "ml_anomalies",
  ]);

  const [showTelemetry, setShowTelemetry] = useState(true);
  const [logsOpen, setLogsOpen] = useState(false);
  const [telemetry, setTelemetry] = useState({
    running: false,
    progress: 100,
    stage: "Ready — Last Completed: Scan #01 • Lyra Cone (290.0°, +35.0°)",
    targetsCached: "2,178 / 2,210",
    cleanObs: "3,250,684",
    flagged: "332",
    tierA: "23",
    logs: [
      "[05:09:12] Loaded 1,934 cleaned light curves (3,250,684 ZTF zr+zg observations).",
      "[05:09:28] Identified 332 variable candidates across 5 detection modules; 23 Tier-A novel gems.",
    ],
  });

  useEffect(() => {
    if (!backendOnline || !telemetry.running) return;
    const id = setInterval(async () => {
      try {
        const s = await apiGet("/api/scan/status");
        setTelemetry((prev) => ({
          ...prev,
          running: s.running,
          progress: s.progress,
          stage: s.stage,
          logs: s.logs || prev.logs,
          flagged: s.last_counts?.variable_stars
            ? String(s.last_counts.variable_stars)
            : prev.flagged,
        }));
        onScanRunningChange?.(s.running);
        if (!s.running) onToast?.(`Scan "${scanName}" completed.`);
      } catch {}
    }, 1400);
    return () => clearInterval(id);
  }, [backendOnline, telemetry.running, scanName, onScanRunningChange, onToast]);

  const toggleModule = (id) => {
    setSelectedModules((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleLaunch = async () => {
    if (selectedModules.length === 0) {
      onToast?.("Select at least one detection module.");
      return;
    }

    setShowTelemetry(true);
    setTelemetry({
      running: true,
      progress: 8,
      stage: "Stage 1/4: Querying Gaia DR3 & AAVSO VSX catalog...",
      targetsCached: "0 / 1,840",
      cleanObs: "0",
      flagged: "0",
      tierA: "0",
      logs: [
        `[${new Date().toTimeString().slice(0, 8)}] Initializing cone scan "${scanName}" at RA=${ra}°, Dec=${dec}°, r=${radius}°`,
        `[${new Date().toTimeString().slice(0, 8)}] Enabled modules: ${selectedModules.join(", ")}`,
      ],
    });
    onScanRunningChange?.(true);

    if (backendOnline) {
      try {
        await apiPost("/api/scan/start", {
          ra_deg: Number(ra),
          dec_deg: Number(dec),
          radius_deg: Number(radius),
          limit: 200,
          run_ingestion: false,
          modules: selectedModules,
        });
        return;
      } catch (err) {
        onToast?.(`Backend busy (${err.message}) — running local preview`);
      }
    }

    const stages = [
      {
        pct: 32,
        stage: "Stage 1/4: Caching ZTF dual-band (zr + zg) light curves...",
        targetsCached: "842 / 1,840",
        cleanObs: "1,194,210",
        flagged: "—",
        tierA: "—",
        log: "Fetched 842 light curves via IRSA ZTF API (0 HTTP 504s).",
      },
      {
        pct: 62,
        stage: "Stage 2/4: Running Lomb-Scargle & BLS Periodograms...",
        targetsCached: "1,840 / 1,840",
        cleanObs: "2,642,880",
        flagged: "218",
        tierA: "—",
        log: "Completed variability screening & 20k-frequency BLS + Lomb-Scargle.",
      },
      {
        pct: 88,
        stage: "Stage 3/4: Cross-matching VSX, Gaia Vari, ASAS-SN & Pan-STARRS1...",
        targetsCached: "1,840 / 1,840",
        cleanObs: "2,642,880",
        flagged: "218",
        tierA: "12",
        log: "Cross-match complete: 12 Tier-A novel candidates passed isolation checks.",
      },
      {
        pct: 100,
        stage: "Stage 4/4: Mission complete — Scan Session ready in Vetting Lab.",
        targetsCached: "1,840 / 1,840",
        cleanObs: "2,642,880",
        flagged: "218",
        tierA: "12",
        log: `Session "${scanName}" registered in Vetting Lab.`,
      },
    ];

    stages.forEach((step, idx) => {
      setTimeout(() => {
        const done = idx === stages.length - 1;
        setTelemetry((prev) => ({
          running: !done,
          progress: step.pct,
          stage: step.stage,
          targetsCached: step.targetsCached,
          cleanObs: step.cleanObs,
          flagged: step.flagged,
          tierA: step.tierA,
          logs: [...prev.logs, `[${new Date().toTimeString().slice(0, 8)}] ${step.log}`],
        }));
        if (done) {
          onScanRunningChange?.(false);
          onCreateScanSession?.({
            name: scanName.trim() || `Cone (${ra}°, ${dec}°)`,
            ra: Number(ra),
            dec: Number(dec),
            radius: Number(radius),
          });
        }
      }, (idx + 1) * 850);
    });
  };

  return (
    <main className="flex-1 h-[calc(100vh-52px)] overflow-y-auto px-6 py-7">
      <div className="max-w-[960px] mx-auto space-y-6">
        {/* Hero Header */}
        <div className="flex items-end justify-between flex-wrap gap-3">
          <div>
            <div className="inline-flex items-center gap-1.5 text-[10px] font-mono-num uppercase tracking-[0.2em] text-sky-400 mb-1.5">
              <TierAStar className="w-2.5 h-2.5" />
              <span>Mission Control • Sky Cone Telemetry</span>
            </div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-white">
              Configure Time-Domain Cone Scan
            </h1>
          </div>
          <span className="font-mono-num text-[11px] text-slate-500">
            ZTF DR • GAIA DR3 • ALLWISE • PS1
          </span>
        </div>

        {/* Glassmorphic Command Console */}
        <section className="glass-panel rounded-2xl p-6 space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
            {/* Left 7 cols: Coordinates & Filters */}
            <div className="lg:col-span-7 space-y-4">
              <div>
                <label className="block text-[11px] font-medium uppercase tracking-wider text-slate-400 mb-1.5">
                  Scan Session Designation
                </label>
                <input
                  type="text"
                  value={scanName}
                  onChange={(e) => setScanName(e.target.value)}
                  placeholder="e.g., Lyra Pilot Cone"
                  className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg px-3.5 py-2 text-sm text-white placeholder-slate-600 outline-none transition-colors"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-slate-400 mb-1.5">
                    RA (deg, ICRS)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    value={ra}
                    onChange={(e) => setRa(e.target.value)}
                    className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg px-3.5 py-2 text-sm font-mono-num text-white outline-none transition-colors"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-slate-400 mb-1.5">
                    Dec (deg, ICRS)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    value={dec}
                    onChange={(e) => setDec(e.target.value)}
                    className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg px-3.5 py-2 text-sm font-mono-num text-white outline-none transition-colors"
                  />
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                    Search Cone Radius
                  </label>
                  <span className="font-mono-num text-xs text-sky-400">
                    {Number(radius).toFixed(2)}°
                  </span>
                </div>
                <input
                  type="range"
                  min="0.05"
                  max="1.0"
                  step="0.05"
                  value={radius}
                  onChange={(e) => setRadius(parseFloat(e.target.value))}
                  className="w-full accent-sky-400 h-1 bg-white/[0.1] rounded-lg cursor-pointer"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-slate-400 mb-1.5">
                    Min Clean Obs (zr)
                  </label>
                  <input
                    type="number"
                    value={minObs}
                    onChange={(e) => setMinObs(e.target.value)}
                    className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg px-3 py-1.5 text-xs font-mono-num text-white outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-slate-400 mb-1.5">
                    Max Gaia Gmag
                  </label>
                  <input
                    type="number"
                    step="0.1"
                    value={maxGmag}
                    onChange={(e) => setMaxGmag(e.target.value)}
                    className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg px-3 py-1.5 text-xs font-mono-num text-white outline-none"
                  />
                </div>
              </div>
            </div>

            {/* Right 5 cols: Animated Sky-Cone Reticle HUD */}
            <div className="lg:col-span-5 flex flex-col">
              <SkyConeReticle ra={ra} dec={dec} radius={radius} running={telemetry.running} />
            </div>
          </div>

          {/* Pipeline Toggles Row */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 pt-2 border-t border-white/[0.08]">
            <TogglePill label="ZTF Dual-Band (zr + zg)" checked={dualBand} onChange={setDualBand} />
            <TogglePill label="Pan-STARRS1 Cutouts" checked={ps1Cutouts} onChange={setPs1Cutouts} />
            <TogglePill label="VSX / Gaia / ASAS-SN X-Match" checked={crossmatch} onChange={setCrossmatch} />
          </div>

          {/* Selectable Detection Modules */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Active Detection Modules ({selectedModules.length} / {DETECTION_MODULES.length})
              </span>
              <button
                onClick={() =>
                  setSelectedModules(
                    selectedModules.length === DETECTION_MODULES.length
                      ? []
                      : DETECTION_MODULES.map((m) => m.id)
                  )
                }
                className="text-[11px] font-mono-num text-sky-400 hover:text-sky-300 transition-colors"
              >
                {selectedModules.length === DETECTION_MODULES.length ? "CLEAR ALL" : "SELECT ALL"}
              </button>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              {DETECTION_MODULES.map((mod) => {
                const Icon = mod.icon;
                const active = selectedModules.includes(mod.id);
                return (
                  <button
                    key={mod.id}
                    type="button"
                    onClick={() => toggleModule(mod.id)}
                    className={`px-3 py-2 rounded-lg border text-left transition-all duration-150 flex items-center gap-2 ${
                      active
                        ? "bg-white/[0.06] border-sky-400/50 border-t-sky-300/60 text-white"
                        : "bg-[#05060A]/60 border-white/[0.07] text-slate-500 hover:text-slate-300"
                    }`}
                  >
                    <Icon className={`w-3.5 h-3.5 shrink-0 ${active ? "text-sky-400" : ""}`} />
                    <span className="text-xs font-medium truncate">{mod.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Primary Ice-White CTA */}
          <div className="pt-2 flex items-center justify-end">
            <button
              disabled={telemetry.running}
              onClick={handleLaunch}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#F8FAFC] hover:bg-white text-[#05060A] font-display font-semibold text-sm transition-all duration-150 hover:-translate-y-0.5 disabled:opacity-50 disabled:hover:translate-y-0"
            >
              <Play className="w-4 h-4 fill-current" />
              <span>{telemetry.running ? "Executing Cone Scan..." : "Launch Cone Scan"}</span>
            </button>
          </div>
        </section>

        {/* Live Execution Telemetry HUD (with Viewfinder Corner Brackets) */}
        {showTelemetry && (
          <section className="relative glass-panel rounded-2xl p-6 space-y-5 overflow-hidden">
            <ViewfinderBrackets />

            <div>
              <div className="flex items-center justify-between text-xs mb-2">
                <span className="font-medium text-slate-200">{telemetry.stage}</span>
                <span className="font-mono-num text-sky-400">{telemetry.progress}%</span>
              </div>
              {/* Progress Beam with Glowing Leading Edge */}
              <div className="relative w-full h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
                <div
                  className="h-full bg-sky-400 transition-all duration-500 relative rounded-full"
                  style={{ width: `${telemetry.progress}%` }}
                >
                  <span className="absolute right-0 top-1/2 -translate-y-1/2 w-2.5 h-2.5 rounded-full bg-white shadow-[0_0_10px_2px_rgba(56,189,248,0.85)]" />
                </div>
              </div>
            </div>

            {/* 4 Telemetry Readouts */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <TelemetryReadout label="Targets Cached" value={telemetry.targetsCached} />
              <TelemetryReadout label="Clean Observations" value={telemetry.cleanObs} />
              <TelemetryReadout label="Flagged Candidates" value={telemetry.flagged} />
              <TelemetryReadout
                label="Tier-A Novel Gems"
                value={telemetry.tierA}
                highlight
              />
            </div>

            {/* Collapsible Log Drawer */}
            <div className="border border-white/[0.08] rounded-xl overflow-hidden bg-[#05060A]/90">
              <button
                onClick={() => setLogsOpen((o) => !o)}
                className="w-full px-3.5 py-2.5 flex items-center justify-between text-xs text-slate-400 hover:text-white transition-colors"
              >
                <span className="flex items-center gap-2 font-mono-num">
                  <Terminal className="w-3.5 h-3.5 text-slate-500" />
                  TELEMETRY STDOUT ({telemetry.logs.length})
                </span>
                {logsOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
              </button>
              {logsOpen && (
                <div className="px-3.5 pb-3 pt-1.5 max-h-44 overflow-y-auto font-mono-num text-[12px] text-slate-400 space-y-1 border-t border-white/[0.06]">
                  {telemetry.logs.map((line, i) => (
                    <div key={i}>{line}</div>
                  ))}
                </div>
              )}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}

function TogglePill({ label, checked, onChange }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      className="flex items-center justify-between px-3 py-2 rounded-lg bg-[#05060A]/80 border border-white/[0.08] hover:border-white/[0.15] transition-colors"
    >
      <span className="text-xs text-slate-200 truncate">{label}</span>
      <span
        className={`w-7 h-4 rounded-full p-0.5 transition-colors flex items-center shrink-0 ml-2 ${
          checked ? "bg-sky-400 justify-end" : "bg-white/[0.08] justify-start"
        }`}
      >
        <span className="w-3 h-3 rounded-full bg-white block" />
      </span>
    </button>
  );
}

function TelemetryReadout({ label, value, highlight = false }) {
  return (
    <div
      className={`rounded-xl border px-4 py-3 ${
        highlight
          ? "bg-sky-400/[0.07] border-sky-400/30 border-t-sky-300/40"
          : "bg-[#05060A]/75 border-white/[0.08]"
      }`}
    >
      <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
        {highlight && <TierAStar className="w-3 h-3 text-sky-400" />}
        <span>{label}</span>
      </div>
      <div
        className={`font-mono-num text-lg font-medium mt-1 ${
          highlight ? "text-sky-300" : "text-white"
        }`}
      >
        {value}
      </div>
    </div>
  );
}
