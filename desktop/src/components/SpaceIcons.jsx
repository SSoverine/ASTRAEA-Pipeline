import React from "react";

/**
 * Custom ASTRAEA Brand Logo:
 * Minimalist 4-point geometric pulsar/star inside a thin orbital reticle ring
 * with 45-degree crosshair ticks, paired with Space Grotesk uppercase wordmark.
 */
export function AppLogo() {
  return (
    <div className="flex items-center gap-2.5 select-none">
      <svg
        viewBox="0 0 32 32"
        className="w-7 h-7 shrink-0"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        {/* Outer thin orbital reticle ring */}
        <circle
          cx="16"
          cy="16"
          r="12.5"
          stroke="#E2E8F0"
          strokeOpacity="0.45"
          strokeWidth="1"
        />
        {/* Subtle 45-degree crosshair ticks */}
        <line x1="6.4" y1="6.4" x2="8.8" y2="8.8" stroke="#E2E8F0" strokeOpacity="0.65" strokeWidth="1" />
        <line x1="25.6" y1="6.4" x2="23.2" y2="8.8" stroke="#E2E8F0" strokeOpacity="0.65" strokeWidth="1" />
        <line x1="6.4" y1="25.6" x2="8.8" y2="23.2" stroke="#E2E8F0" strokeOpacity="0.65" strokeWidth="1" />
        <line x1="25.6" y1="25.6" x2="23.2" y2="23.2" stroke="#E2E8F0" strokeOpacity="0.65" strokeWidth="1" />
        {/* Crisp 4-point geometric pulsar/star */}
        <path
          d="M16 5.5L17.9 14.1L26.5 16L17.9 17.9L16 26.5L14.1 17.9L5.5 16L14.1 14.1L16 5.5Z"
          fill="#FFFFFF"
        />
        {/* Pale-cyan/silver glint core */}
        <circle cx="16" cy="16" r="1.75" fill="#E2E8F0" />
      </svg>

      <div className="flex items-center gap-2">
        <span className="font-display font-bold uppercase tracking-[0.2em] text-[14px] text-white leading-none">
          ASTRAEA
        </span>
        <span className="px-1.5 py-0.5 rounded bg-white/[0.05] border border-white/[0.08] font-mono-num text-[9px] text-slate-400 leading-none">
          v1.0 • ZTF/GAIA
        </span>
      </div>
    </div>
  );
}

/** Crisp 4-point star (✦) SVG icon for Tier-A novel discoveries */
export function TierAStar({ className = "w-3 h-3 text-sky-400" }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="currentColor">
      <path d="M8 0.8L9.65 6.35L15.2 8L9.65 9.65L8 15.2L6.35 9.65L0.8 8L6.35 6.35L8 0.8Z" />
    </svg>
  );
}

/** SpaceX / Telescope HUD corner brackets overlay */
export function ViewfinderBrackets({ className = "" }) {
  return (
    <div className={`pointer-events-none absolute inset-0 ${className}`}>
      <span className="absolute top-0 left-0 w-3 h-3 border-t border-l border-white/35" />
      <span className="absolute top-0 right-0 w-3 h-3 border-t border-r border-white/35" />
      <span className="absolute bottom-0 left-0 w-3 h-3 border-b border-l border-white/35" />
      <span className="absolute bottom-0 right-0 w-3 h-3 border-b border-r border-white/35" />
    </div>
  );
}

/** Animated Sky-Cone Reticle Illustration for Mission Control */
export function SkyConeReticle({ ra, dec, radius, running }) {
  const clampedR = Math.max(0.05, Math.min(1.0, Number(radius) || 0.2));
  // Visual cone circle radius in SVG units (20 to 62)
  const conePx = 18 + clampedR * 44;

  return (
    <div className="relative w-full h-full min-h-[210px] rounded-xl bg-[#05060A]/90 border border-white/[0.08] flex flex-col items-center justify-center p-4 overflow-hidden select-none">
      <ViewfinderBrackets />

      <svg viewBox="0 0 180 180" className="w-40 h-40">
        {/* Coordinate Grid Rings */}
        <circle cx="90" cy="90" r="76" fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth="1" />
        <circle cx="90" cy="90" r="52" fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth="1" strokeDasharray="2 3" />
        <circle cx="90" cy="90" r="28" fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth="1" />

        {/* Crosshair Axes */}
        <line x1="10" y1="90" x2="170" y2="90" stroke="rgba(255,255,255,0.07)" strokeWidth="1" />
        <line x1="90" y1="10" x2="90" y2="170" stroke="rgba(255,255,255,0.07)" strokeWidth="1" />

        {/* Subtle field stars */}
        {[
          [52, 48, 1.1],
          [124, 58, 1.4],
          [66, 128, 1.0],
          [134, 118, 1.2],
          [104, 42, 0.9],
          [44, 102, 1.2],
          [116, 138, 1.0],
        ].map(([cx, cy, r], i) => (
          <circle key={i} cx={cx} cy={cy} r={r} fill="rgba(248,250,252,0.45)" />
        ))}

        {/* Dynamic Search Cone Circle */}
        <circle
          cx="90"
          cy="90"
          r={conePx}
          fill="rgba(56,189,248,0.06)"
          stroke="#38BDF8"
          strokeOpacity="0.65"
          strokeWidth="1.2"
          strokeDasharray="4 3"
        />

        {/* Animated Radar Sweep Arm */}
        <g className={running ? "animate-reticle-sweep" : ""} style={{ transformOrigin: "90px 90px" }}>
          <line
            x1="90"
            y1="90"
            x2="90"
            y2={90 - conePx}
            stroke="#38BDF8"
            strokeOpacity={running ? "0.9" : "0.35"}
            strokeWidth="1.25"
          />
          <circle cx="90" cy={90 - conePx} r="2.2" fill="#38BDF8" />
        </g>

        {/* Center Target Star */}
        <path
          d="M90 84L91.1 88.9L96 90L91.1 91.1L90 96L88.9 91.1L84 90L88.9 88.9L90 84Z"
          fill="#F8FAFC"
        />
      </svg>

      <div className="mt-2 flex items-center gap-3 text-[10px] font-mono-num text-slate-400">
        <span>RA {Number(ra || 0).toFixed(2)}°</span>
        <span className="text-white/20">|</span>
        <span>
          DEC {Number(dec || 0) >= 0 ? "+" : ""}
          {Number(dec || 0).toFixed(2)}°
        </span>
        <span className="text-white/20">|</span>
        <span className="text-sky-400">FOV {(clampedR * 2).toFixed(2)}°</span>
      </div>
    </div>
  );
}
