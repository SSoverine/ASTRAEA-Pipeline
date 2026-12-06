import React from "react";
import { Download, FileCode2, FileText } from "lucide-react";
import { TierAStar } from "./SpaceIcons";

function triggerDownload(filename, content, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export default function ApprovedCatalogScreen({ scans, onOpenTarget, onToast }) {
  const grouped = scans
    .map((scan) => ({
      scan,
      approved: scan.stars.filter((s) => s.status === "approved"),
    }))
    .filter((g) => g.approved.length > 0);

  const allApproved = grouped.flatMap((g) =>
    g.approved.map((s) => ({ ...s, scanName: g.scan.name }))
  );

  const handleExportCsv = () => {
    const header = [
      "scan_session",
      "source_id",
      "ra_deg",
      "dec_deg",
      "coord_j2000",
      "gmag",
      "classification",
      "period_days",
      "amp_mag",
      "stetson_j",
      "ruwe",
      "w1_w2",
    ];
    const lines = [
      header.join(","),
      ...allApproved.map((s) =>
        [
          `"${s.scanName}"`,
          s.source_id,
          s.ra?.toFixed(6) ?? "",
          s.dec?.toFixed(6) ?? "",
          `"${s.coord_sexagesimal || ""}"`,
          s.gmag?.toFixed(3) ?? "",
          s.classification || "",
          s.period_days ? s.period_days.toFixed(6) : "",
          s.amp?.toFixed(3) ?? "",
          s.stetson_j?.toFixed(2) ?? "",
          s.ruwe?.toFixed(2) ?? "",
          s.w1_w2 != null ? s.w1_w2.toFixed(2) : "",
        ].join(",")
      ),
    ];
    triggerDownload("astraea_approved_catalog.csv", lines.join("\n"), "text/csv;charset=utf-8");
    onToast?.(`Exported ${allApproved.length} approved targets to CSV`);
  };

  const handleExportLatex = () => {
    const rows = allApproved
      .map(
        (s) =>
          `Gaia DR3 ${s.source_id} & ${s.coord_sexagesimal || "--"} & ${s.gmag?.toFixed(2) ?? "--"} & ${
            s.period_days ? s.period_days.toFixed(5) : "--"
          } & ${s.amp?.toFixed(2) ?? "--"} & ${s.classification || "VAR"} \\\\`
      )
      .join("\n");
    const tex = `\\begin{table*}[t]
\\centering
\\caption{Newly Discovered Variable Stars and Extragalactic Transients (ASTRAEA / ZTF)}
\\begin{tabular}{lccccc}
\\hline
Gaia DR3 ID & Coordinates (J2000) & $G$ (mag) & Period (d) & Amp (mag) & Type \\\\
\\hline
${rows}
\\hline
\\end{tabular}
\\end{table*}\n`;
    navigator.clipboard?.writeText(tex);
    triggerDownload("astraea_catalog_oejv.tex", tex);
    onToast?.("Exported OEJV/RNAAS LaTeX table (copied & downloaded)");
  };

  const handleExportVsxBatch = () => {
    const blocks = allApproved
      .map(
        (s) =>
          `# Gaia DR3 ${s.source_id} (${s.scanName})\n` +
          `Coords (J2000): ${s.coord_sexagesimal || `${s.ra} ${s.dec}`}\n` +
          `Type: ${s.classification || "ROT"}\n` +
          `Period (d): ${s.period_days ? s.period_days.toFixed(6) : "N/A"}\n` +
          `Gmag: ${s.gmag?.toFixed(2) ?? "N/A"} | Amp: ${s.amp?.toFixed(2) ?? "N/A"} | Stetson J: ${
            s.stetson_j?.toFixed(2) ?? "N/A"
          }\n`
      )
      .join("\n---\n\n");
    triggerDownload("astraea_vsx_batch.txt", blocks);
    onToast?.(`Generated VSX batch file (${allApproved.length} targets)`);
  };

  return (
    <main className="flex-1 h-[calc(100vh-52px)] overflow-y-auto px-6 py-7">
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-white/[0.08] pb-5">
          <div>
            <div className="inline-flex items-center gap-1.5 text-[10px] font-mono-num uppercase tracking-[0.2em] text-sky-400 mb-1.5">
              <TierAStar className="w-2.5 h-2.5" />
              <span>Discovery Catalog • Vetted Science Archive</span>
            </div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-white">
              Approved Discoveries ({allApproved.length})
            </h1>
          </div>

          <div className="flex items-center gap-2">
            <button
              disabled={allApproved.length === 0}
              onClick={handleExportCsv}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-xs font-medium text-slate-200 transition-colors disabled:opacity-40"
            >
              <Download className="w-3.5 h-3.5 text-slate-400" />
              <span>Export CSV</span>
            </button>
            <button
              disabled={allApproved.length === 0}
              onClick={handleExportLatex}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-xs font-medium text-slate-200 transition-colors disabled:opacity-40"
            >
              <FileCode2 className="w-3.5 h-3.5 text-sky-400" />
              <span>Export LaTeX (OEJV/RNAAS)</span>
            </button>
            <button
              disabled={allApproved.length === 0}
              onClick={handleExportVsxBatch}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#F8FAFC] hover:bg-white text-xs font-display font-semibold text-[#05060A] transition-all hover:-translate-y-0.5 disabled:opacity-40"
            >
              <FileText className="w-3.5 h-3.5" />
              <span>Generate VSX Batch File</span>
            </button>
          </div>
        </div>

        {grouped.length === 0 ? (
          <div className="glass-panel rounded-2xl p-12 text-center text-sm text-slate-400">
            No approved discoveries yet. Press <kbd className="kbd-cap mx-1">A</kbd> in Vetting Lab to approve targets.
          </div>
        ) : (
          grouped.map(({ scan, approved }) => (
            <section key={scan.id} className="glass-panel rounded-2xl overflow-hidden">
              <div className="px-5 py-3.5 border-b border-white/[0.08] flex items-center justify-between bg-white/[0.02]">
                <div className="flex items-center gap-3">
                  <TierAStar className="w-3 h-3 text-sky-400" />
                  <h2 className="font-display text-sm font-semibold text-white">{scan.name}</h2>
                  <span className="font-mono-num text-xs text-slate-500">
                    ({scan.ra.toFixed(1)}°, {scan.dec >= 0 ? "+" : ""}
                    {scan.dec.toFixed(1)}° • r={scan.radius.toFixed(2)}°)
                  </span>
                </div>
                <span className="px-2 py-0.5 rounded-full text-[11px] font-mono-num bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  {approved.length} Approved
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-white/[0.06] text-[10px] font-mono-num uppercase tracking-wider text-slate-500">
                      <th className="py-2.5 px-5">Gaia DR3 ID</th>
                      <th className="py-2.5 px-4">Coordinates (J2000)</th>
                      <th className="py-2.5 px-4">Type</th>
                      <th className="py-2.5 px-4 text-right">Gmag</th>
                      <th className="py-2.5 px-4 text-right">Period (d)</th>
                      <th className="py-2.5 px-4 text-right">Amp (m)</th>
                      <th className="py-2.5 px-4 text-right">Stetson J</th>
                      <th className="py-2.5 px-4 text-right">RUWE</th>
                      <th className="py-2.5 px-5 text-right">W1−W2</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05] text-xs">
                    {approved.map((s) => (
                      <tr
                        key={s.source_id}
                        onClick={() => onOpenTarget(scan.id, s.source_id)}
                        className="hover:bg-white/[0.04] cursor-pointer transition-colors"
                      >
                        <td className="py-3 px-5 font-mono-num text-white font-medium">
                          {s.source_id}
                        </td>
                        <td className="py-3 px-4 font-mono-num text-slate-400">
                          {s.coord_sexagesimal || `${s.ra.toFixed(4)} ${s.dec.toFixed(4)}`}
                        </td>
                        <td className="py-3 px-4">
                          <span className="px-2 py-0.5 rounded text-[11px] font-mono-num bg-sky-400/15 text-sky-300 border border-sky-400/30">
                            {s.classification}
                          </span>
                        </td>
                        <td className="py-3 px-4 text-right font-mono-num text-white">
                          {s.gmag?.toFixed(2) ?? "—"}
                        </td>
                        <td className="py-3 px-4 text-right font-mono-num text-[#FBBF24]">
                          {s.period_days ? s.period_days.toFixed(5) : "Aperiodic"}
                        </td>
                        <td className="py-3 px-4 text-right font-mono-num text-slate-300">
                          {s.amp?.toFixed(2) ?? "—"}
                        </td>
                        <td className="py-3 px-4 text-right font-mono-num text-[#34D399]">
                          {s.stetson_j?.toFixed(2) ?? "—"}
                        </td>
                        <td className="py-3 px-4 text-right font-mono-num text-slate-400">
                          {s.ruwe?.toFixed(2) ?? "—"}
                        </td>
                        <td className="py-3 px-5 text-right font-mono-num text-slate-400">
                          {s.w1_w2 != null ? s.w1_w2.toFixed(2) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ))
        )}
      </div>
    </main>
  );
}
