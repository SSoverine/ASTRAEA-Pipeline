#!/usr/bin/env python3
"""High-efficiency unattended sky-cone scanner with strict wall-clock time budget.

Designed for 8-hour overnight runs:
1. Queries Gaia DR3 + AAVSO VSX for the configured sky cone.
2. Fetches ZTF light curves with adaptive throttling until (hours - reserve) elapses,
   atomically caching every star so nothing is ever lost.
3. Runs parallelized preprocessing (12 cores) -> Parquet.
4. Runs variability screening + parallelized LS/BLS periodograms (16 cores)
   + Exoplanet / Supernova / Quasar / ML-Anomaly detectors.
5. Runs secondary catalog vetting + parallelized Tier-A diagnostic plotting (12 cores)
   and writes a morning summary report to reports/morning_report.md.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from src.catalog import build_candidate_catalog
from src.detectors.exoplanets import run_exoplanet_detector
from src.detectors.other_stars import run_ml_anomaly_detector
from src.detectors.quasars_galaxies import run_quasar_galaxy_detector
from src.detectors.supernovae import run_supernova_detector
from src.periodogram import run_periodogram_search
from src.preprocess import preprocess_light_curves
from src.variability import run_variability_screening
from src.vetting import run_vetting
from src.ztf_fetcher import FetchStats, ZTFFetcher


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run an optimized, time-budgeted end-to-end ZTF discovery scan."
    )
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--hours", type=float, default=8.0, help="Total wall-clock budget in hours (default: 8.0).")
    parser.add_argument(
        "--reserve-minutes",
        type=float,
        default=25.0,
        help="Minutes reserved at the end for parallel preprocessing, periodograms & vetting (default: 25).",
    )
    parser.add_argument("--ra", type=float, default=None, help="Override cone_search.ra_deg.")
    parser.add_argument("--dec", type=float, default=None, help="Override cone_search.dec_deg.")
    parser.add_argument("--radius", type=float, default=None, help="Override cone_search.radius_deg (e.g., 0.55 for 8h).")
    parser.add_argument("--limit", type=int, default=None, help="Optional max stars to process.")
    parser.add_argument(
        "--modules",
        nargs="+",
        default=["variable_stars", "exoplanets", "supernovae", "quasars_galaxies", "ml_anomalies"],
        help="Detection modules to run.",
    )
    parser.add_argument("--skip-fetch", action="store_true", help="Skip Gaia/ZTF network fetch and use cached CSVs.")
    parser.add_argument("--skip-catalogs", action="store_true", help="Skip online secondary catalog cross-match in vetting.")
    return parser.parse_args(argv)


def configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


def write_morning_report(
    report_path: Path,
    config: dict[str, Any],
    elapsed_sec: float,
    fetch_stats: FetchStats | None,
    prep_stats: Any,
    var_stats: Any,
    per_stats: Any,
    vet_df: pd.DataFrame,
    module_counts: dict[str, int],
) -> None:
    cone = config["cone_search"]
    tier_a = vet_df[vet_df["tier_a"] == True].copy() if (not vet_df.empty and "tier_a" in vet_df.columns) else pd.DataFrame()
    novel_tier_a = (
        tier_a[tier_a["is_novel_candidate"] == True]
        if (not tier_a.empty and "is_novel_candidate" in tier_a.columns)
        else tier_a
    )

    lines = [
        f"# Overnight ZTF Scan Report — {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "## Run Summary",
        f"- **Sky Cone:** `RA = {cone['ra_deg']}°`, `Dec = {cone['dec_deg']:+}°`, `Radius = {cone['radius_deg']}°`",
        f"- **Elapsed Wall-Clock Time:** `{elapsed_sec / 3600.0:.2f} hours` (`{elapsed_sec:.1f}s`)",
    ]
    if fetch_stats is not None:
        lines.append(
            f"- **ZTF Fetch:** `downloaded={fetch_stats.downloaded}`, `cached={fetch_stats.cached}`, "
            f"`empty={fetch_stats.empty}`, `failed={fetch_stats.failed}`, `deferred_by_budget={fetch_stats.skipped_deadline}`"
        )
    lines.extend(
        [
            f"- **Cleaned Dataset:** `{prep_stats.stars_retained:,}` stars retained (`{prep_stats.total_obs_final:,}` clean `zr+zg` obs)",
            f"- **Variability Candidates Flagged:** `{var_stats.candidates_flagged:,}`",
            f"- **Periodograms Analyzed:** `{per_stats.stars_analyzed:,}` (`sig_ls={per_stats.significant_ls}`, `sig_bls={per_stats.significant_bls}`)",
            f"- **Tier-A Novel Discoveries:** **`{len(novel_tier_a)}`**",
            "",
            "## Multi-Module Detection Counts",
        ]
    )
    for mod, cnt in module_counts.items():
        lines.append(f"- `{mod}`: **{cnt}** candidates")

    if not novel_tier_a.empty:
        lines.extend(["", "## Top 30 Tier-A Novel Candidates", ""])
        cols = [
            "source_id", "gmag", "stetson_j", "reduced_chi2_zr", "von_neumann_eta_zr",
            "ls_period_days", "ls_power", "ls_fap", "ls_zg_fap", "bls_snr", "plot_path",
        ]
        avail = [c for c in cols if c in novel_tier_a.columns]
        try:
            lines.append(novel_tier_a[avail].head(30).to_markdown(index=False))
        except ImportError:
            lines.append("```text\n" + novel_tier_a[avail].head(30).to_string(index=False) + "\n```")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    t0 = time.monotonic()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = Path(f"reports/scan_{stamp}.log")
    configure_logging(log_file)
    logger = logging.getLogger("run_scan")

    with args.config.open("r", encoding="utf-8") as fh:
        config = yaml.safe_load(fh)

    if args.ra is not None:
        config["cone_search"]["ra_deg"] = args.ra
    if args.dec is not None:
        config["cone_search"]["dec_deg"] = args.dec
    if args.radius is not None:
        config["cone_search"]["radius_deg"] = args.radius

    fetch_budget_sec = max(60.0, args.hours * 3600.0 - args.reserve_minutes * 60.0)
    fetch_deadline = t0 + fetch_budget_sec

    logger.info(
        "=== STARTING OPTIMIZED %.2fh SCAN (RA=%.3f, Dec=%+.3f, r=%.3f deg, fetch_budget=%.2fh) ===",
        args.hours,
        config["cone_search"]["ra_deg"],
        config["cone_search"]["dec_deg"],
        config["cone_search"]["radius_deg"],
        fetch_budget_sec / 3600.0,
    )

    fetch_stats: FetchStats | None = None
    if args.skip_fetch:
        cand_csv = Path(config["paths"]["catalog_dir"]) / "gaia_unknown_candidates.csv"
        if not cand_csv.exists():
            raise FileNotFoundError(f"Cached catalog not found: {cand_csv}")
        work_df = pd.read_csv(cand_csv)
        work_df["source_id"] = work_df["source_id"].astype(str)
        if args.limit:
            work_df = work_df.head(args.limit).copy()
        logger.info("Loaded %d candidates from %s (--skip-fetch).", len(work_df), cand_csv)
    else:
        candidates_df, cat_stats = build_candidate_catalog(config)
        work_df = candidates_df.head(args.limit).copy() if args.limit else candidates_df
        fetcher = ZTFFetcher(config)
        fetch_stats = fetcher.fetch_all(work_df, deadline_monotonic=fetch_deadline)

    # Phase 2: Parallel preprocessing
    t_prep = time.monotonic()
    prep_stats = preprocess_light_curves(work_df, config)
    logger.info("Phase 2 (Parallel Preprocess) finished in %.1fs.", time.monotonic() - t_prep)

    # Phase 3: Variability + Parallel Periodograms + Extra Detectors
    t_ana = time.monotonic()
    _, candidates_df, var_stats = run_variability_screening(config)
    _, per_stats = run_periodogram_search(candidates_df, config)

    module_counts: dict[str, int] = {"variable_stars": per_stats.stars_analyzed}
    selected = set(args.modules)
    if "exoplanets" in selected:
        module_counts["exoplanets"] = len(run_exoplanet_detector(config))
    if "supernovae" in selected:
        module_counts["supernovae"] = len(run_supernova_detector(config))
    if "quasars_galaxies" in selected:
        module_counts["quasars_galaxies"] = len(run_quasar_galaxy_detector(config))
    if "ml_anomalies" in selected:
        module_counts["ml_anomalies"] = len(run_ml_anomaly_detector(config))
    logger.info("Phase 3 (Parallel Analysis & Detectors) finished in %.1fs.", time.monotonic() - t_ana)

    # Phase 4: Vetting + Parallel Tier-A Plots
    t_vet = time.monotonic()
    vet_df, vet_stats = run_vetting(config, skip_catalogs=args.skip_catalogs)
    logger.info("Phase 4 (Parallel Vetting & Plots) finished in %.1fs.", time.monotonic() - t_vet)

    elapsed = time.monotonic() - t0
    report_path = Path("reports/morning_report.md")
    write_morning_report(
        report_path, config, elapsed, fetch_stats, prep_stats, var_stats, per_stats, vet_df, module_counts
    )
    logger.info("=== SCAN COMPLETE in %.1fs (%.2fh). Report: %s ===", elapsed, elapsed / 3600.0, report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
