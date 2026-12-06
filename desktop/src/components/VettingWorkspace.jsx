import React, { useEffect, useMemo, useRef, useState } from "react";
import Plotly from "plotly.js-dist-min";
import {
  Search,
  Copy,
  Check,
  ExternalLink,
  RotateCcw,
  AlertTriangle,
  X,
  ArrowRight,
  Image as ImageIcon,
} from "lucide-react";
import { apiUrl, openExternalUrl } from "../api";
import { TierAStar, ViewfinderBrackets } from "./SpaceIcons";

const CLASSIFICATIONS = ["ROT", "BY", "EA", "EW", "QSO", "CV", "AGB", "SN", "EXO"];

const STATUS_DOT = {
  approved: "bg-emerald-400",
  blend: "bg-amber-400",
  rejected: "bg-rose-500",
  unreviewed: "bg-slate-600",
};

const STATUS_PILL = {
  approved: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  blend: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  rejected: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  unreviewed: "bg-white/[0.04] text-slate-400 border-white/[0.08]",
};

const QUICK_FILTERS = [
  { id: "all", label: "All" },
  { id: "tier_a", label: "✦ Tier-A" },
  { id: "unreviewed", label: "Unreviewed" },
  { id: "high_amp", label: "Amp >0.3m" },
  { id: "approved", label: "Approved" },
];

const TRANSPARENT_LAYOUT = {
  paper_bgcolor: "rgba(0,0,0,0)",
  plot_bgcolor: "rgba(0,0,0,0)",
  font: { family: "JetBrains Mono, monospace", color: "#94A3B8", size: 10 },
  margin: { l: 50, r: 16, t: 22, b: 34 },
  hovermode: "closest",
  showlegend: true,
  legend: {
    orientation: "h",
    x: 0,
    y: 1.14,
    bgcolor: "rgba(0,0,0,0)",
    font: { family: "Inter, sans-serif", size: 10, color: "#94A3B8" },
  },
};

const PLOT_CONFIG = {
  responsive: true,
  displaylogo: false,
  modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d", "toggleSpikelines"],
};

function median(arr) {
  if (!arr || arr.length === 0) return 0;
  const s = [...arr].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : 0.5 * (s[m - 1] + s[m]);
}

function binnedMedian(phases, mags, nBins = 24) {
  const bx = [];
  const by = [];
  for (let b = 0; b < nBins; b++) {
    const lo = b / nBins;
    const hi = (b + 1) / nBins;
    const vals = [];
    for (let i = 0; i < phases.length; i++) {
      if (phases[i] >= lo && phases[i] < hi) vals.push(mags[i]);
    }
    if (vals.length >= 2) {
      vals.sort((a, b2) => a - b2);
      const mid = Math.floor(vals.length / 2);
      bx.push((lo + hi) / 2);
      by.push(vals.length % 2 ? vals[mid] : 0.5 * (vals[mid - 1] + vals[mid]));
    }
  }
  return { bx, by };
}

function fmt(val, digits = 2, suffix = "") {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return `${Number(val).toFixed(digits)}${suffix}`;
}

function fmtSci(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  const n = Number(val);
  if (n === 0) return "0";
  return n < 1e-3 ? n.toExponential(1) : n.toFixed(3);
}

function PlotlySurface({ data, layout, onPointClick }) {
  const ref = useRef(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    Plotly.react(el, data, layout, PLOT_CONFIG);

    const handleClick = (ev) => {
      if (onPointClick && ev?.points?.length > 0) onPointClick(ev.points[0]);
    };
    if (onPointClick) el.on("plotly_click", handleClick);

    const ro = new ResizeObserver(() => {
      if (el) Plotly.Plots.resize(el);
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      if (el && onPointClick && el.removeListener) {
        el.removeListener("plotly_click", handleClick);
      }
    };
  }, [data, layout, onPointClick]);

  return <div ref={ref} className="w-full h-full min-h-0" />;
}

export default function VettingWorkspace({
  activeScan,
  filteredStars,
  selectedId,
  onSelectStar,
  quickFilter,
  onChangeQuickFilter,
  searchQuery,
  onChangeSearchQuery,
  targetDetail,
  loadingTarget,
  backendOnline,
  onDecision,
  onClassificationChange,
  onNext,
  onCopyRemarks,
  onExportPng,
  exportingPng,
}) {
  const [copiedId, setCopiedId] = useState(false);
  const [showNeighbors, setShowNeighbors] = useState(true);
  const [imgError, setImgError] = useState(false);

  const [basePeriod, setBasePeriod] = useState(1.0);
  const [harmonic, setHarmonic] = useState(1);
  const [periodInput, setPeriodInput] = useState("1.00000");
  const [perMode, setPerMode] = useState("ls");

  useEffect(() => {
    setImgError(false);
  }, [targetDetail?.source_id, activeScan?.id]);

  useEffect(() => {
    const p = targetDetail?.telemetry?.best_period || targetDetail?.telemetry?.ls_period || 1.0;
    const numP = Number(p) > 0 ? Number(p) : 1.0;
    setBasePeriod(numP);
    setHarmonic(1);
    setPeriodInput(numP.toFixed(5));
  }, [targetDetail?.source_id, targetDetail?.telemetry?.best_period, targetDetail?.telemetry?.ls_period]);

  const effectivePeriod = useMemo(() => {
    const parsed = parseFloat(periodInput);
    const base = Number.isFinite(parsed) && parsed > 0 ? parsed : basePeriod;
    return Math.max(0.01, base * harmonic);
  }, [periodInput, basePeriod, harmonic]);

  const reviewedCount = useMemo(
    () => (activeScan?.stars || []).filter((s) => s.status !== "unreviewed").length,
    [activeScan]
  );
  const totalInScan = activeScan?.stars?.length || 0;
  const progressPct = totalInScan > 0 ? Math.round((reviewedCount / totalInScan) * 100) : 0;

  // 1. Raw Light Curve
  const rawPlot = useMemo(() => {
    if (!targetDetail) return { data: [], layout: TRANSPARENT_LAYOUT };
    const zr = targetDetail.light_curve.zr;
    const zg = targetDetail.light_curve.zg;
    return {
      data: [
        {
          x: zr.mjd,
          y: zr.mag,
          error_y: { type: "data", array: zr.magerr, visible: true, color: "rgba(251,113,133,0.28)", thickness: 0.8, width: 0 },
          mode: "markers",
          type: "scattergl",
          name: `ZTF r (${zr.mjd.length})`,
          marker: { color: "#FB7185", size: 4, opacity: 0.84 },
        },
        {
          x: zg.mjd,
          y: zg.mag,
          error_y: { type: "data", array: zg.magerr, visible: true, color: "rgba(52,211,153,0.28)", thickness: 0.8, width: 0 },
          mode: "markers",
          type: "scattergl",
          name: `ZTF g (${zg.mjd.length})`,
          marker: { color: "#34D399", size: 3.8, symbol: "square", opacity: 0.8 },
        },
      ],
      layout: {
        ...TRANSPARENT_LAYOUT,
        xaxis: { title: { text: "MJD (days)", font: { size: 10 } }, gridcolor: "rgba(255,255,255,0.05)", zeroline: false },
        yaxis: { title: { text: "Mag", font: { size: 10 } }, autorange: "reversed", gridcolor: "rgba(255,255,255,0.05)", zeroline: false },
      },
    };
  }, [targetDetail]);

  // 2. Phase-Folded Light Curve
  const phasePlot = useMemo(() => {
    if (!targetDetail) return { data: [], layout: TRANSPARENT_LAYOUT };
    const zr = targetDetail.light_curve.zr;
    const zg = targetDetail.light_curve.zg;
    const p = effectivePeriod;
    const t0 = zr.mjd.length > 0 ? zr.mjd[0] : 0;

    const phR = zr.mjd.map((t) => ((((t - t0) / p) % 1) + 1) % 1);
    const phG = zg.mjd.map((t) => ((((t - t0) / p) % 1) + 1) % 1);
    const shift = zg.mag.length > 0 ? median(zr.mag) - median(zg.mag) : 0;
    const { bx, by } = binnedMedian(phR, zr.mag, 24);

    return {
      data: [
        {
          x: [...phR, ...phR.map((v) => v + 1)],
          y: [...zr.mag, ...zr.mag],
          mode: "markers",
          type: "scattergl",
          name: "ZTF r",
          marker: { color: "#FB7185", size: 3.8, opacity: 0.56 },
        },
        {
          x: [...phG, ...phG.map((v) => v + 1)],
          y: [...zg.mag.map((m) => m + shift), ...zg.mag.map((m) => m + shift)],
          mode: "markers",
          type: "scattergl",
          name: `ZTF g (${shift >= 0 ? "+" : ""}${shift.toFixed(2)})`,
          marker: { color: "#34D399", size: 3.5, symbol: "square", opacity: 0.45 },
        },
        {
          x: [...bx, ...bx.map((v) => v + 1)],
          y: [...by, ...by],
          mode: "lines",
          type: "scatter",
          name: "Median",
          line: { color: "#F8FAFC", width: 2 },
        },
      ],
      layout: {
        ...TRANSPARENT_LAYOUT,
        margin: { l: 48, r: 12, t: 18, b: 34 },
        xaxis: { title: { text: `Phase (P = ${p.toFixed(5)} d)`, font: { size: 10 } }, range: [0, 2], gridcolor: "rgba(255,255,255,0.05)", zeroline: false },
        yaxis: { title: { text: "Mag (r)", font: { size: 10 } }, autorange: "reversed", gridcolor: "rgba(255,255,255,0.05)", zeroline: false },
      },
    };
  }, [targetDetail, effectivePeriod]);

  // 3. Periodogram
  const periodogramPlot = useMemo(() => {
    if (!targetDetail) return { data: [], layout: TRANSPARENT_LAYOUT };
    const per = targetDetail.periodogram || {};
    const data = [];
    if (perMode === "ls" || perMode === "both") {
      data.push({
        x: per.ls_periods || [],
        y: per.ls_power || [],
        mode: "lines",
        type: "scatter",
        name: "Lomb-Scargle",
        line: { color: "#FBBF24", width: 1.25 },
      });
    }
    if (perMode === "bls" || perMode === "both") {
      data.push({
        x: per.bls_periods || [],
        y: per.bls_snr || [],
        mode: "lines",
        type: "scatter",
        name: "BLS SNR",
        yaxis: perMode === "both" ? "y2" : "y",
        line: { color: "#38BDF8", width: 1.15 },
      });
    }

    return {
      data,
      layout: {
        ...TRANSPARENT_LAYOUT,
        margin: { l: 46, r: perMode === "both" ? 40 : 12, t: 18, b: 34 },
        xaxis: { title: { text: "Period (d, log)", font: { size: 10 } }, type: "log", gridcolor: "rgba(255,255,255,0.05)", zeroline: false },
        yaxis: { title: { text: perMode === "bls" ? "BLS SNR" : "LS Power", font: { size: 10 } }, gridcolor: "rgba(255,255,255,0.05)", zeroline: false },
        ...(perMode === "both"
          ? { yaxis2: { title: { text: "BLS", font: { size: 10 } }, overlaying: "y", side: "right", showgrid: false } }
          : {}),
        shapes: [
          { type: "line", x0: 0.5, x1: 0.5, y0: 0, y1: 1, yref: "paper", line: { color: "rgba(255,255,255,0.2)", width: 1, dash: "dot" } },
          { type: "line", x0: 1.0, x1: 1.0, y0: 0, y1: 1, yref: "paper", line: { color: "rgba(255,255,255,0.28)", width: 1, dash: "dash" } },
          { type: "line", x0: effectivePeriod, x1: effectivePeriod, y0: 0, y1: 1, yref: "paper", line: { color: "#FB7185", width: 1.2, dash: "dash" } },
        ],
      },
    };
  }, [targetDetail, perMode, effectivePeriod]);

  const handlePeriodClick = (pt) => {
    if (pt && typeof pt.x === "number" && pt.x > 0) {
      setBasePeriod(pt.x);
      setHarmonic(1);
      setPeriodInput(pt.x.toFixed(5));
    }
  };

  const tel = targetDetail?.telemetry || {};
  const neighbors = targetDetail?.neighbors || [];
  const useLiveCutout = backendOnline && activeScan?.isLiveBackend && !imgError;

  const vsxUrl = targetDetail
    ? `https://www.aavso.org/vsx/index.php?view=results.get&coords=${encodeURIComponent(targetDetail.coord_sexagesimal)}&size=1&unit=2`
    : "#";
  const simbadUrl = targetDetail
    ? `https://simbad.cds.unistra.fr/simbad/sim-coo?Coord=${targetDetail.ra}+${targetDetail.dec}&Radius=10&Radius.unit=arcsec`
    : "#";
  const aladinUrl = targetDetail
    ? `https://aladin.cds.unistra.fr/AladinLite/?target=${targetDetail.ra}%20${targetDetail.dec}&fov=0.02&survey=CDS%2FP%2FPanSTARRS%2FDR1%2Fcolor-z-zg-g`
    : "#";

  return (
    <div className="flex-1 h-[calc(100vh-52px)] overflow-hidden flex">
      {/* LEFT PANE: Active Scan Candidate Queue (300px) */}
      <section className="w-[300px] shrink-0 bg-[#0B0D14]/80 backdrop-blur-md border-r border-white/[0.08] flex flex-col h-full select-none">
        {/* Active Scan Progress & Filter Controls */}
        <div className="p-3.5 border-b border-white/[0.08] space-y-2.5">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-display font-medium text-slate-200 truncate">
              Queue • {filteredStars.length} Targets
            </span>
            <span className="font-mono-num text-sky-400">
              {reviewedCount}/{totalInScan} vetted
            </span>
          </div>

          <div className="w-full h-1 rounded-full bg-white/[0.06] overflow-hidden">
            <div
              className="h-full bg-sky-400 transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>

          <div className="relative pt-0.5">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-[53%] -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onChangeSearchQuery(e.target.value)}
              placeholder="Search Gaia DR3 ID..."
              className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg pl-8 pr-3 py-1.5 text-xs font-mono-num text-white placeholder-slate-600 outline-none transition-colors"
            />
          </div>

          <div className="flex flex-wrap gap-1">
            {QUICK_FILTERS.map((f) => {
              const active = quickFilter === f.id;
              return (
                <button
                  key={f.id}
                  onClick={() => onChangeQuickFilter(f.id)}
                  className={`px-2 py-0.5 rounded-md text-[10px] font-medium border transition-colors ${
                    active
                      ? "bg-sky-400/15 text-sky-300 border-sky-400/40"
                      : "bg-[#05060A]/60 text-slate-400 border-white/[0.07] hover:text-slate-200"
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Scan-Isolated Candidate List */}
        <div className="flex-1 overflow-y-auto divide-y divide-white/[0.05]">
          {filteredStars.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              No targets match active filters.
            </div>
          ) : (
            filteredStars.map((star) => {
              const active = star.source_id === selectedId;
              const dot = STATUS_DOT[star.status] || STATUS_DOT.unreviewed;
              const ampPct = Math.min(100, Math.max(8, Math.round(((star.amp || 0.05) / 0.8) * 100)));
              return (
                <button
                  key={star.source_id}
                  onClick={() => onSelectStar(star.source_id)}
                  className={`w-full text-left px-3.5 py-2.5 transition-colors duration-150 flex flex-col gap-1.5 ${
                    active
                      ? "bg-white/[0.06] border-l-2 border-l-sky-400"
                      : "hover:bg-white/[0.03] border-l-2 border-l-transparent"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dot}`} />
                      <span className="text-[11px] font-mono-num text-slate-100 truncate">
                        {star.source_id}
                      </span>
                    </div>
                    {star.tier_a && (
                      <span className="inline-flex items-center gap-1 px-1.5 py-px rounded bg-sky-400/10 border border-sky-400/30 text-[9px] font-mono-num text-sky-300 shrink-0">
                        <TierAStar className="w-2.5 h-2.5 text-sky-400" />
                        A
                      </span>
                    )}
                  </div>

                  <div className="flex items-center justify-between text-[10px] font-mono-num text-slate-400 pl-3.5">
                    <span>G {star.gmag != null ? star.gmag.toFixed(2) : "—"}</span>
                    <span>
                      {star.period_days != null ? `P ${star.period_days.toFixed(2)}d` : "Aperiodic"}
                    </span>
                    {/* Tiny inline amplitude bar */}
                    <div className="flex items-center gap-1.5" title={`Amplitude: ${star.amp?.toFixed(2) ?? "—"} mag`}>
                      <div className="w-9 h-1 rounded-full bg-white/[0.08] overflow-hidden">
                        <div
                          className="h-full bg-[#FB7185] rounded-full"
                          style={{ width: `${ampPct}%` }}
                        />
                      </div>
                      <span className="text-[9px] text-slate-500">
                        {star.amp != null ? star.amp.toFixed(2) : "—"}
                      </span>
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </section>

      {/* CENTER PANE: Interactive Science Stage (Fluid) */}
      <main className="flex-1 min-w-0 flex flex-col h-full overflow-hidden">
        {/* Target Header Bar */}
        <div className="h-[50px] shrink-0 px-4 border-b border-white/[0.08] bg-[#0B0D14]/65 backdrop-blur-md flex items-center justify-between gap-3">
          {!targetDetail ? (
            <div className="h-5 w-60 rounded bg-white/[0.06] animate-pulse" />
          ) : (
            <>
              <div className="flex items-center gap-2.5 min-w-0">
                <button
                  onClick={() => {
                    navigator.clipboard?.writeText(targetDetail.source_id);
                    setCopiedId(true);
                    setTimeout(() => setCopiedId(false), 1400);
                  }}
                  className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] border-t-white/[0.14] text-xs font-mono-num text-white transition-colors"
                  title="Copy Gaia DR3 ID"
                >
                  <span className="text-slate-500">GAIA DR3</span>
                  <span className="font-medium">{targetDetail.source_id}</span>
                  {copiedId ? (
                    <Check className="w-3.5 h-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="w-3 h-3 text-slate-500" />
                  )}
                </button>

                <span className="text-xs font-mono-num text-slate-400 hidden xl:inline">
                  {targetDetail.coord_sexagesimal}
                </span>

                <span
                  className={`px-2 py-0.5 rounded-md text-[10px] font-mono-num uppercase border ${
                    STATUS_PILL[targetDetail.status] || STATUS_PILL.unreviewed
                  }`}
                >
                  {targetDetail.status}
                </span>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <select
                  value={targetDetail.classification || "ROT"}
                  onChange={(e) => onClassificationChange(e.target.value)}
                  className="bg-[#05060A] border border-white/[0.12] focus:border-sky-400 rounded-lg px-2.5 py-1 text-xs font-mono-num text-sky-300 outline-none cursor-pointer"
                >
                  {CLASSIFICATIONS.map((c) => (
                    <option key={c} value={c} className="bg-[#0B0D14]">
                      {c}
                    </option>
                  ))}
                </select>

                <div className="h-4 w-px bg-white/[0.08]" />

                {[
                  { label: "VSX", url: vsxUrl },
                  { label: "SIMBAD", url: simbadUrl },
                  { label: "Aladin", url: aladinUrl },
                ].map((link) => (
                  <button
                    key={link.label}
                    onClick={() => openExternalUrl(link.url)}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-white/[0.03] hover:bg-white/[0.08] border border-white/[0.08] text-[11px] text-slate-300 transition-colors"
                  >
                    <span>{link.label}</span>
                    <ExternalLink className="w-2.5 h-2.5 text-slate-500" />
                  </button>
                ))}
              </div>
            </>
          )}
        </div>

        {/* Stacked Glassmorphic Plot Containers */}
        <div className="flex-1 min-h-0 p-3.5 flex flex-col gap-3">
          {/* Top Plot (48%) */}
          <div className="h-[48%] min-h-0 glass-panel rounded-xl p-3 flex flex-col">
            <div className="flex items-center justify-between mb-1 px-1 shrink-0">
              <span className="font-display text-xs font-medium text-white">
                Raw Dual-Band ZTF Photometry
              </span>
              <span className="font-mono-num text-[10px] text-slate-500">
                MJD vs. MAG (INVERTED)
              </span>
            </div>
            <div className="flex-1 min-h-0">
              {loadingTarget || !targetDetail ? (
                <div className="w-full h-full rounded-lg bg-white/[0.03] animate-pulse" />
              ) : (
                <PlotlySurface data={rawPlot.data} layout={rawPlot.layout} />
              )}
            </div>
          </div>

          {/* Bottom Split (52%) */}
          <div className="h-[52%] min-h-0 grid grid-cols-2 gap-3">
            {/* Phase-Folded */}
            <div className="glass-panel rounded-xl p-3 flex flex-col min-h-0">
              <div className="flex items-center justify-between gap-2 mb-1 px-1 shrink-0">
                <span className="font-display text-xs font-medium text-white">
                  Phase-Folded
                </span>

                <div className="flex items-center gap-1 bg-[#05060A]/90 border border-white/[0.08] rounded-lg p-0.5">
                  {[0.5, 1, 2].map((h) => (
                    <button
                      key={h}
                      onClick={() => setHarmonic(h)}
                      className={`px-1.5 py-0.5 rounded text-[10px] font-mono-num transition-colors ${
                        harmonic === h
                          ? "bg-sky-400 text-[#05060A] font-semibold"
                          : "text-slate-400 hover:text-white"
                      }`}
                    >
                      {h}×
                    </button>
                  ))}
                  <input
                    type="number"
                    step="0.0001"
                    value={periodInput}
                    onChange={(e) => setPeriodInput(e.target.value)}
                    className="w-20 bg-transparent px-1.5 py-0.5 text-[10px] font-mono-num text-[#FBBF24] outline-none text-right"
                  />
                  <button
                    onClick={() => {
                      const p = targetDetail?.telemetry?.best_period || 1.0;
                      setBasePeriod(p);
                      setHarmonic(1);
                      setPeriodInput(Number(p).toFixed(5));
                    }}
                    title="Reset period"
                    className="p-1 text-slate-500 hover:text-white"
                  >
                    <RotateCcw className="w-3 h-3" />
                  </button>
                </div>
              </div>

              <div className="flex-1 min-h-0">
                {loadingTarget || !targetDetail ? (
                  <div className="w-full h-full rounded-lg bg-white/[0.03] animate-pulse" />
                ) : (
                  <PlotlySurface data={phasePlot.data} layout={phasePlot.layout} />
                )}
              </div>
            </div>

            {/* Periodogram */}
            <div className="glass-panel rounded-xl p-3 flex flex-col min-h-0">
              <div className="flex items-center justify-between gap-2 mb-1 px-1 shrink-0">
                <span className="font-display text-xs font-medium text-white">
                  Lomb-Scargle / BLS Periodogram
                </span>

                <div className="flex items-center gap-0.5 bg-[#05060A]/90 border border-white/[0.08] rounded-lg p-0.5">
                  {[
                    { id: "ls", label: "LS" },
                    { id: "bls", label: "BLS" },
                    { id: "both", label: "Both" },
                  ].map((m) => (
                    <button
                      key={m.id}
                      onClick={() => setPerMode(m.id)}
                      className={`px-2 py-0.5 rounded text-[10px] font-medium transition-colors ${
                        perMode === m.id
                          ? "bg-white/[0.1] text-[#FBBF24]"
                          : "text-slate-500 hover:text-white"
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex-1 min-h-0">
                {loadingTarget || !targetDetail ? (
                  <div className="w-full h-full rounded-lg bg-white/[0.03] animate-pulse" />
                ) : (
                  <PlotlySurface
                    data={periodogramPlot.data}
                    layout={periodogramPlot.layout}
                    onPointClick={handlePeriodClick}
                  />
                )}
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* RIGHT PANE: Cutout HUD & Telemetry Inspector (320px) */}
      <aside className="w-[320px] shrink-0 bg-[#0B0D14]/80 backdrop-blur-md border-l border-white/[0.08] flex flex-col h-full">
        <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
          {/* Pan-STARRS1 Cutout with Viewfinder Corner Brackets */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-display text-xs font-medium text-white">
                PS1 Optical Viewfinder
              </span>
              <button
                type="button"
                onClick={() => setShowNeighbors((s) => !s)}
                className="flex items-center gap-1.5 text-[11px] text-slate-400 hover:text-white transition-colors"
              >
                <span>Gaia Overlay</span>
                <span
                  className={`w-7 h-4 rounded-full p-0.5 transition-colors flex items-center ${
                    showNeighbors ? "bg-sky-400 justify-end" : "bg-white/[0.08] justify-start"
                  }`}
                >
                  <span className="w-3 h-3 rounded-full bg-white block" />
                </span>
              </button>
            </div>

            <div className="relative w-full aspect-square rounded-xl overflow-hidden bg-[#05060A] border border-white/[0.08]">
              {loadingTarget || !targetDetail ? (
                <div className="w-full h-full bg-white/[0.03] animate-pulse" />
              ) : (
                <>
                  {useLiveCutout ? (
                    <img
                      src={apiUrl(`/api/cutout/${targetDetail.source_id}`)}
                      alt={`PS1 ${targetDetail.source_id}`}
                      onError={() => setImgError(true)}
                      className="w-full h-full object-cover select-none"
                    />
                  ) : (
                    <svg viewBox="-10 -10 20 20" className="w-full h-full bg-[#05060A]">
                      <defs>
                        <radialGradient id="astraeaStar" cx="50%" cy="50%" r="50%">
                          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.95" />
                          <stop offset="35%" stopColor="#CBD5E1" stopOpacity="0.45" />
                          <stop offset="100%" stopColor="#05060A" stopOpacity="0" />
                        </radialGradient>
                        <radialGradient id="astraeaNeighbor" cx="50%" cy="50%" r="50%">
                          <stop offset="0%" stopColor="#FDE68A" stopOpacity="0.85" />
                          <stop offset="100%" stopColor="#05060A" stopOpacity="0" />
                        </radialGradient>
                      </defs>
                      <circle cx="0" cy="0" r="2.1" fill="url(#astraeaStar)" />
                      {neighbors.map((nb) => (
                        <circle
                          key={`s-${nb.source_id}`}
                          cx={-nb.dra_arcsec}
                          cy={-nb.ddec_arcsec}
                          r={nb.gmag && nb.gmag < 13 ? 3.2 : 1.4}
                          fill="url(#astraeaNeighbor)"
                        />
                      ))}
                    </svg>
                  )}

                  {/* Telescope HUD Crosshair, Gaia Circles & 10" Scale Bar */}
                  <svg
                    viewBox="-10 -10 20 20"
                    className="absolute inset-0 w-full h-full pointer-events-none"
                  >
                    <circle
                      cx="0"
                      cy="0"
                      r="2.0"
                      fill="none"
                      stroke="#38BDF8"
                      strokeOpacity="0.8"
                      strokeWidth="0.14"
                      strokeDasharray="0.4 0.25"
                    />
                    <line x1="-0.9" y1="0" x2="-0.28" y2="0" stroke="#38BDF8" strokeWidth="0.14" />
                    <line x1="0.28" y1="0" x2="0.9" y2="0" stroke="#38BDF8" strokeWidth="0.14" />
                    <line x1="0" y1="-0.9" x2="0" y2="-0.28" stroke="#38BDF8" strokeWidth="0.14" />
                    <line x1="0" y1="0.28" x2="0" y2="0.9" stroke="#38BDF8" strokeWidth="0.14" />

                    {showNeighbors &&
                      neighbors.map((nb) => {
                        const cx = -nb.dra_arcsec;
                        const cy = -nb.ddec_arcsec;
                        if (Math.abs(cx) > 10 || Math.abs(cy) > 10) return null;
                        return (
                          <circle
                            key={nb.source_id}
                            cx={cx}
                            cy={cy}
                            r="0.8"
                            fill="none"
                            stroke="#FBBF24"
                            strokeWidth="0.14"
                          />
                        );
                      })}

                    <line x1="-8.6" y1="8.6" x2="1.4" y2="8.6" stroke="rgba(248,250,252,0.75)" strokeWidth="0.16" />
                    <text
                      x="-3.6"
                      y="7.8"
                      fill="rgba(248,250,252,0.8)"
                      fontSize="1.05"
                      textAnchor="middle"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      10&quot;
                    </text>
                  </svg>

                  {/* 4 Telescope Viewfinder Corner Brackets */}
                  <ViewfinderBrackets className="m-2" />
                </>
              )}
            </div>
          </div>

          {/* 2-Column Monospace Telemetry Grid */}
          <div className="space-y-2">
            <span className="font-display text-xs font-medium text-white">
              Astrophysical Telemetry
            </span>
            <div className="grid grid-cols-2 gap-1.5">
              <TelemetryCell
                label="Distance"
                value={tel.dist_ly != null ? `${Number(tel.dist_ly).toLocaleString()} ly` : "—"}
              />
              <TelemetryCell
                label="RUWE"
                value={fmt(tel.ruwe, 2)}
                tone={tel.ruwe > 1.4 ? "text-amber-400" : ""}
              />
              <TelemetryCell label="BP − RP" value={fmt(tel.bp_rp, 2)} />
              <TelemetryCell
                label="AllWISE W1−W2"
                value={fmt(tel.w1_w2, 2)}
                tone={tel.w1_w2 > 0.8 ? "text-sky-400" : ""}
              />
              <TelemetryCell
                label="FAP (r / g)"
                value={`${fmtSci(tel.ls_fap)} / ${fmtSci(tel.ls_zg_fap)}`}
              />
              <TelemetryCell
                label="Stetson J"
                value={fmt(tel.stetson_j, 2)}
                tone={tel.stetson_j >= 0.8 ? "text-emerald-400" : ""}
              />
              <TelemetryCell label="Skewness" value={fmt(tel.skewness, 2)} />
              <TelemetryCell label="BLS SNR" value={fmt(tel.bls_snr, 1)} />
            </div>
          </div>
        </div>

        {/* Tactile Pinned Bottom Action Dock */}
        <div className="p-3.5 border-t border-white/[0.08] bg-[#0B0D14]/95 space-y-2 shrink-0">
          <div className="grid grid-cols-3 gap-1.5">
            <button
              disabled={!targetDetail}
              onClick={() => onDecision("approved")}
              className={`py-2 rounded-lg text-xs font-medium border transition-colors flex items-center justify-center gap-1 ${
                targetDetail?.status === "approved"
                  ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40"
                  : "bg-white/[0.03] hover:bg-emerald-500/15 text-slate-200 border-white/[0.08]"
              }`}
            >
              <Check className="w-3.5 h-3.5 text-emerald-400" />
              <span>Approve</span>
              <kbd className="kbd-cap">A</kbd>
            </button>

            <button
              disabled={!targetDetail}
              onClick={() => onDecision("blend")}
              className={`py-2 rounded-lg text-xs font-medium border transition-colors flex items-center justify-center gap-1 ${
                targetDetail?.status === "blend"
                  ? "bg-amber-500/20 text-amber-300 border-amber-500/40"
                  : "bg-white/[0.03] hover:bg-amber-500/15 text-slate-200 border-white/[0.08]"
              }`}
            >
              <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />
              <span>Blend</span>
              <kbd className="kbd-cap">B</kbd>
            </button>

            <button
              disabled={!targetDetail}
              onClick={() => onDecision("rejected")}
              className={`py-2 rounded-lg text-xs font-medium border transition-colors flex items-center justify-center gap-1 ${
                targetDetail?.status === "rejected"
                  ? "bg-rose-500/20 text-rose-300 border-rose-500/40"
                  : "bg-white/[0.03] hover:bg-rose-500/15 text-slate-200 border-white/[0.08]"
              }`}
            >
              <X className="w-3.5 h-3.5 text-rose-400" />
              <span>Reject</span>
              <kbd className="kbd-cap">R</kbd>
            </button>
          </div>

          {/* Primary Ice-White Next Button */}
          <button
            disabled={!targetDetail}
            onClick={onNext}
            className="w-full py-2 rounded-lg bg-[#F8FAFC] hover:bg-white text-[#05060A] text-xs font-display font-semibold transition-all duration-150 flex items-center justify-center gap-1.5 disabled:opacity-40"
          >
            <span>Next Target</span>
            <ArrowRight className="w-3.5 h-3.5" />
            <span className="ml-1 px-1.5 py-0.5 rounded bg-black/10 font-mono-num text-[9px]">
              SPACE
            </span>
          </button>

          <div className="grid grid-cols-2 gap-1.5 pt-0.5">
            <button
              disabled={!targetDetail}
              onClick={onCopyRemarks}
              className="py-1.5 rounded-lg bg-white/[0.03] hover:bg-white/[0.07] border border-white/[0.08] text-[11px] text-slate-300 transition-colors flex items-center justify-center gap-1.5 disabled:opacity-40"
            >
              <Copy className="w-3 h-3 text-slate-400" />
              <span>Copy VSX</span>
            </button>
            <button
              disabled={!targetDetail || exportingPng}
              onClick={onExportPng}
              className="py-1.5 rounded-lg bg-white/[0.03] hover:bg-white/[0.07] border border-white/[0.08] text-[11px] text-slate-300 transition-colors flex items-center justify-center gap-1.5 disabled:opacity-40"
            >
              <ImageIcon className="w-3 h-3 text-slate-400" />
              <span>{exportingPng ? "Saving..." : "Export PNG"}</span>
            </button>
          </div>
        </div>
      </aside>
    </div>
  );
}

function TelemetryCell({ label, value, tone = "" }) {
  return (
    <div className="bg-[#05060A]/80 border border-white/[0.07] rounded-lg px-2.5 py-2">
      <div className="text-[10px] text-slate-500 leading-tight">{label}</div>
      <div className={`font-mono-num text-[11px] font-medium mt-0.5 truncate ${tone || "text-slate-100"}`}>
        {value}
      </div>
    </div>
  );
}
