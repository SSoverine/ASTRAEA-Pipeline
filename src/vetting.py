"""Candidate vetting: secondary catalog cross-matching and diagnostic light-curve plots."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import astropy.units as u
import matplotlib
import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord
from astropy.timeseries import LombScargle
from tqdm import tqdm

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from src.catalog import DEFAULT_VIZIER_SERVERS, _query_vizier_with_fallback  # noqa: E402

logger = logging.getLogger(__name__)


@dataclass
class VettingStats:
    """Summary statistics from candidate vetting."""

    candidates_vetted: int
    novel_candidates: int
    catalog_matches: dict[str, int]
    plots_generated: int
    vetted_csv_path: Path
    plots_dir: Path


def _extract_coords_deg(df: pd.DataFrame, preferred_ra: str, preferred_dec: str) -> tuple[np.ndarray, np.ndarray]:
    """Extract (ra_deg, dec_deg) arrays from a VizieR table DataFrame."""
    pairs = [
        (preferred_ra, preferred_dec),
        ("_RAJ2000", "_DEJ2000"),
        ("RAJ2000", "DEJ2000"),
        ("RA_ICRS", "DE_ICRS"),
    ]
    ra_col = dec_col = None
    for rc, dc in pairs:
        if rc in df.columns and dc in df.columns:
            ra_col, dec_col = rc, dc
            break

    if ra_col is None or dec_col is None:
        raise ValueError(f"Could not locate RA/Dec columns in table: {list(df.columns)}")

    if np.issubdtype(df[ra_col].dtype, np.number) and np.issubdtype(df[dec_col].dtype, np.number):
        ra_vals = pd.to_numeric(df[ra_col], errors="coerce").to_numpy(dtype=float)
        dec_vals = pd.to_numeric(df[dec_col], errors="coerce").to_numpy(dtype=float)
        return ra_vals, dec_vals

    coords = SkyCoord(
        df[ra_col].astype(str).tolist(),
        df[dec_col].astype(str).tolist(),
        unit=(u.hourangle, u.deg),
        frame="icrs",
    )
    return coords.ra.deg, coords.dec.deg


def _crossmatch_secondary_catalogs(
    candidates_df: pd.DataFrame,
    config: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Cross-match candidates against external variable-star catalogs via VizieR."""
    out_df = candidates_df.copy()
    vet_cfg = config.get("vetting", {})
    cone = config["cone_search"]
    cat_cfg = config["catalog"]

    ra_deg = float(cone["ra_deg"])
    dec_deg = float(cone["dec_deg"])
    radius_deg = float(cone["radius_deg"]) + float(cone.get("vsx_padding_deg", 0.05))
    thresh_arcsec = float(vet_cfg.get("crossmatch_radius_arcsec", 5.0))
    timeout = int(cat_cfg.get("vizier_timeout_sec", 120))
    servers = list(cat_cfg.get("vizier_servers", DEFAULT_VIZIER_SERVERS))
    secondary_cats: dict[str, dict[str, str]] = vet_cfg.get("secondary_catalogs", {})

    match_counts: dict[str, int] = {}
    if out_df.empty or not secondary_cats:
        out_df["is_novel_candidate"] = True
        return out_df, match_counts

    cand_coords = SkyCoord(
        ra=out_df["ra"].to_numpy(dtype=float) * u.deg,
        dec=out_df["dec"].to_numpy(dtype=float) * u.deg,
        frame="icrs",
    )
    center = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")

    any_matched = np.zeros(len(out_df), dtype=bool)

    for cat_key, cat_spec in secondary_cats.items():
        vizier_id = str(cat_spec["vizier_id"])
        ra_col = str(cat_spec.get("ra_col", "RAJ2000"))
        dec_col = str(cat_spec.get("dec_col", "DEJ2000"))
        label_col = str(cat_spec.get("label_col", "Type"))

        in_col = f"in_{cat_key}"
        lbl_col = f"{cat_key}_label"
        out_df[in_col] = False
        out_df[lbl_col] = ""

        try:
            logger.info("Cross-matching against %s (%s)...", cat_key, vizier_id)
            tables = _query_vizier_with_fallback(
                center=center,
                radius=radius_deg * u.deg,
                catalog_id=vizier_id,
                columns=["_RAJ2000", "_DEJ2000", "*"],
                timeout=timeout,
                servers=servers,
            )
            if not tables or len(tables) == 0:
                match_counts[cat_key] = 0
                continue

            cat_df = tables[0].to_pandas()
            if cat_df.empty:
                match_counts[cat_key] = 0
                continue

            cat_ra, cat_dec = _extract_coords_deg(cat_df, ra_col, dec_col)
            valid = np.isfinite(cat_ra) & np.isfinite(cat_dec)
            if not np.any(valid):
                match_counts[cat_key] = 0
                continue

            cat_df = cat_df.loc[valid].reset_index(drop=True)
            cat_coords = SkyCoord(
                ra=cat_ra[valid] * u.deg,
                dec=cat_dec[valid] * u.deg,
                frame="icrs",
            )

            idx, sep2d, _ = cand_coords.match_to_catalog_sky(cat_coords)
            matched = sep2d <= (thresh_arcsec * u.arcsec)
            out_df[in_col] = matched
            any_matched |= matched

            if label_col in cat_df.columns:
                labels = cat_df[label_col].astype(str).to_numpy()
                out_df.loc[matched, lbl_col] = labels[idx[matched]]

            match_counts[cat_key] = int(np.sum(matched))
            logger.info("  %s: %d/%d candidates matched (<= %.1f\")", cat_key, match_counts[cat_key], len(out_df), thresh_arcsec)

        except Exception as exc:
            logger.warning("Secondary catalog %s (%s) query failed: %s", cat_key, vizier_id, exc)
            match_counts[cat_key] = -1

    out_df["is_novel_candidate"] = ~any_matched
    return out_df, match_counts


def _binned_phase_curve(
    phase: np.ndarray,
    mag: np.ndarray,
    n_bins: int = 25,
) -> tuple[np.ndarray, np.ndarray]:
    if len(phase) < n_bins:
        return np.array([]), np.array([])
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    centers: list[float] = []
    medians: list[float] = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (phase >= lo) & (phase < hi)
        if np.sum(mask) >= 3:
            centers.append(0.5 * (lo + hi))
            medians.append(float(np.median(mag[mask])))
    return np.array(centers), np.array(medians)


def _plot_candidate_card(
    row: pd.Series,
    star_lc: pd.DataFrame,
    out_path: Path,
    config: dict[str, Any],
) -> None:
    """Generate a 2x2 diagnostic vetting card for a single variable-star candidate."""
    var_cfg = config.get("variability", {})
    per_cfg = config.get("periodogram", {})
    vet_cfg = config.get("vetting", {})

    primary = str(var_cfg.get("primary_band", "zr"))
    secondary = str(var_cfg.get("secondary_band", "zg"))
    min_p = float(per_cfg.get("min_period_days", 0.05))
    max_p = float(per_cfg.get("max_period_days", 100.0))
    alias_periods = [float(p) for p in per_cfg.get("alias_periods_days", [1.0, 0.5, 29.53059])]
    alias_tol = float(per_cfg.get("alias_tolerance_frac", 0.015))
    n_bins = int(vet_cfg.get("phase_bins", 25))

    df_p = star_lc[star_lc["filtercode"] == primary].sort_values("mjd")
    df_s = star_lc[star_lc["filtercode"] == secondary].sort_values("mjd")

    mjd_p = df_p["mjd"].to_numpy(dtype=float)
    mag_p = df_p["mag"].to_numpy(dtype=float)
    err_p = df_p["magerr"].to_numpy(dtype=float)

    mjd_s = df_s["mjd"].to_numpy(dtype=float)
    mag_s = df_s["mag"].to_numpy(dtype=float)
    err_s = df_s["magerr"].to_numpy(dtype=float)

    period = float(row.get("best_period_days", np.nan))
    if not np.isfinite(period) or period <= 0:
        period = float(row.get("ls_period_days", 1.0))
    if not np.isfinite(period) or period <= 0:
        period = 1.0

    # Choose reference epoch t0 (BLS transit epoch if BLS selected, else faintest primary epoch)
    method = str(row.get("suggested_method", "lomb_scargle"))
    t0 = float(row.get("bls_t0_mjd", np.nan)) if method == "bls" else np.nan
    if not np.isfinite(t0) and len(mjd_p) > 0:
        t0 = float(mjd_p[int(np.argmax(mag_p))])
    elif not np.isfinite(t0):
        t0 = 0.0

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 8.5), dpi=130)
    ax_raw, ax_per, ax_p1, ax_p2 = axes.ravel()

    # 1. Top-left: Unfolded Light Curve
    if len(mjd_p) > 0:
        ax_raw.errorbar(
            mjd_p, mag_p, yerr=err_p, fmt="o", ms=2.5, alpha=0.65,
            color="#c0392b", ecolor="#e6b0aa", elinewidth=0.6, label=f"{primary} (n={len(mjd_p)})"
        )
    if len(mjd_s) > 0:
        ax_raw.errorbar(
            mjd_s, mag_s, yerr=err_s, fmt="s", ms=2.2, alpha=0.55,
            color="#1f77b4", ecolor="#aed6f1", elinewidth=0.6, label=f"{secondary} (n={len(mjd_s)})"
        )
    ax_raw.invert_yaxis()
    ax_raw.set_xlabel("MJD (days)")
    ax_raw.set_ylabel("Magnitude")
    ax_raw.set_title("Unfolded ZTF Light Curve")
    ax_raw.legend(loc="best", fontsize=8, framealpha=0.85)
    ax_raw.grid(alpha=0.25, linestyle="--")

    # 2. Top-right: Lomb-Scargle Periodogram
    if len(mjd_p) >= 10:
        baseline = float(np.max(mjd_p) - np.min(mjd_p))
        eff_max_p = min(max_p, max(min_p * 2.0, baseline / 2.0))
        ls = LombScargle(mjd_p, mag_p, err_p)
        freqs, power = ls.autopower(
            minimum_frequency=1.0 / eff_max_p,
            maximum_frequency=1.0 / min_p,
            samples_per_peak=5,
        )
        periods = 1.0 / freqs
        ax_per.plot(periods, power, color="#2c3e50", lw=0.7)
        for ap in alias_periods:
            if min_p <= ap <= eff_max_p:
                ax_per.axvspan(ap * (1 - alias_tol), ap * (1 + alias_tol), color="#f39c12", alpha=0.18)
        ax_per.axvline(period, color="#c0392b", ls="--", lw=1.2, label=f"P = {period:.5f} d")
        ax_per.set_xscale("log")
        ax_per.legend(loc="best", fontsize=8, framealpha=0.85)
    ax_per.set_xlabel("Period (days, log scale)")
    ax_per.set_ylabel("Lomb-Scargle Power")
    ax_per.set_title("Lomb-Scargle Periodogram (orange = alias bands)")
    ax_per.grid(alpha=0.25, linestyle="--")

    # Helper to draw phase-folded panel for P or 2P
    color_shift = (
        float(np.median(mag_p) - np.median(mag_s))
        if len(mag_p) > 0 and len(mag_s) > 0
        else 0.0
    )

    def _draw_phase_panel(ax: plt.Axes, fold_p: float, title: str) -> None:
        if len(mjd_p) > 0:
            ph_p = ((mjd_p - t0) / fold_p) % 1.0
            ax.errorbar(
                np.concatenate([ph_p, ph_p + 1.0]),
                np.concatenate([mag_p, mag_p]),
                yerr=np.concatenate([err_p, err_p]),
                fmt="o", ms=2.4, alpha=0.45, color="#c0392b", ecolor="#e6b0aa",
                elinewidth=0.5, label=primary,
            )
            bc, bm = _binned_phase_curve(ph_p, mag_p, n_bins=n_bins)
            if len(bc) > 0:
                ax.plot(
                    np.concatenate([bc, bc + 1.0]),
                    np.concatenate([bm, bm]),
                    color="#641e16", lw=1.8, label=f"{primary} binned median",
                )
        if len(mjd_s) > 0:
            ph_s = ((mjd_s - t0) / fold_p) % 1.0
            mag_s_shifted = mag_s + color_shift
            ax.scatter(
                np.concatenate([ph_s, ph_s + 1.0]),
                np.concatenate([mag_s_shifted, mag_s_shifted]),
                s=7, alpha=0.35, color="#1f77b4",
                label=f"{secondary} ({color_shift:+.2f} mag)",
            )
        ax.invert_yaxis()
        ax.set_xlim(0.0, 2.0)
        ax.set_xlabel(f"Phase (P = {fold_p:.5f} d)")
        ax.set_ylabel("Magnitude")
        ax.set_title(title)
        ax.legend(loc="best", fontsize=7.5, framealpha=0.85)
        ax.grid(alpha=0.25, linestyle="--")

    # 3. Bottom-left: Phase-folded at P
    _draw_phase_panel(ax_p1, period, f"Phase-Folded at P = {period:.5f} d")

    # 4. Bottom-right: Phase-folded at 2P
    _draw_phase_panel(ax_p2, 2.0 * period, f"Phase-Folded at 2P = {2.0 * period:.5f} d")

    sid = str(row["source_id"])
    ra = float(row.get("ra", np.nan))
    dec = float(row.get("dec", np.nan))
    gmag = float(row.get("gmag", np.nan))
    ls_fap = float(row.get("ls_fap", np.nan))
    bls_snr = float(row.get("bls_snr", np.nan))
    stetson_j = float(row.get("stetson_j", np.nan))
    novel_tag = "NOVEL CANDIDATE" if bool(row.get("is_novel_candidate", True)) else "CATALOG MATCHED"

    fig.suptitle(
        f"Gaia DR3 {sid}  |  RA={ra:.5f}, Dec={dec:+.5f}  |  G={gmag:.2f}  |  {novel_tag}\n"
        f"Method={method}  |  P={period:.5f} d  |  LS FAP={ls_fap:.2e}  |  BLS SNR={bls_snr:.2f}  |  Stetson J={stetson_j:.2f}",
        fontsize=10.5,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def _plot_worker(task: tuple[dict[str, Any], pd.DataFrame, str, dict[str, Any]]) -> tuple[str, str]:
    row_dict, star_lc, out_png_str, config = task
    out_png = Path(out_png_str)
    _plot_candidate_card(pd.Series(row_dict), star_lc, out_png, config)
    return str(row_dict["source_id"]), str(out_png)


def run_vetting(
    config: dict[str, Any],
    top_k: int | None = None,
    skip_catalogs: bool = False,
) -> tuple[pd.DataFrame, VettingStats]:
    """Cross-match periodogram candidates against secondary catalogs and generate diagnostic plots."""
    paths = config["paths"]
    vet_cfg = config.get("vetting", {})
    perf_cfg = config.get("performance", {})

    parquet_path = Path(paths["processed_parquet"])
    periodogram_path = Path(paths["periodogram_csv"])
    variability_path = Path(paths["variability_csv"])
    vetted_csv_path = Path(paths["vetted_csv"])
    plots_dir = Path(paths["vetting_plots_dir"])
    vetted_csv_path.parent.mkdir(parents=True, exist_ok=True)
    plots_dir.mkdir(parents=True, exist_ok=True)

    if not periodogram_path.exists():
        raise FileNotFoundError(
            f"Periodogram results not found: {periodogram_path}. Run analyze.py first."
        )

    per_df = pd.read_csv(periodogram_path)
    if per_df.empty:
        per_df.to_csv(vetted_csv_path, index=False)
        return per_df, VettingStats(0, 0, {}, 0, vetted_csv_path, plots_dir)

    per_df["source_id"] = per_df["source_id"].astype(str)

    # Merge variability stats (Stetson J, chi2, eta) if available
    if variability_path.exists():
        var_df = pd.read_csv(variability_path)
        var_df["source_id"] = var_df["source_id"].astype(str)
        extra_cols = [c for c in var_df.columns if c not in per_df.columns or c == "source_id"]
        per_df = per_df.merge(var_df[extra_cols], on="source_id", how="left")

    # Prioritize Tier-A multi-band / high-Stetson-J / low-eta discoveries first for plotting
    dual_ls = (
        per_df.get("ls_fap", pd.Series(1.0, index=per_df.index)).fillna(1.0) <= 1e-10
    ) & (
        per_df.get("ls_zg_fap", pd.Series(1.0, index=per_df.index)).fillna(1.0) <= 1e-4
    ) & (
        per_df.get("ls_power", pd.Series(0.0, index=per_df.index)).fillna(0.0) >= 0.15
    )
    high_sj = per_df.get("stetson_j", pd.Series(0.0, index=per_df.index)).fillna(0.0) >= 0.8
    low_eta = (
        per_df.get("von_neumann_eta_zr", pd.Series(2.0, index=per_df.index)).fillna(2.0) <= 1.0
    ) & (
        per_df.get("reduced_chi2_zr", pd.Series(0.0, index=per_df.index)).fillna(0.0) >= 2.5
    )
    per_df["tier_a"] = dual_ls | high_sj | low_eta
    per_df = per_df.sort_values(
        ["tier_a", "stetson_j", "ls_power", "bls_snr"],
        ascending=[False, False, False, False],
        ignore_index=True,
    )

    max_plots = int(vet_cfg.get("max_plots", 100))
    work_df = per_df.head(top_k).copy() if (top_k is not None and top_k > 0) else per_df.copy()

    # Step 1: Secondary catalog cross-matching
    if skip_catalogs:
        work_df["is_novel_candidate"] = True
        match_counts: dict[str, int] = {}
        logger.info("Skipping secondary catalog cross-matching (--skip-catalogs).")
    else:
        work_df, match_counts = _crossmatch_secondary_catalogs(work_df, config)

    # Step 2: Generate diagnostic plots in parallel (up to max_plots)
    plot_target_ids = work_df["source_id"].head(max_plots).tolist()
    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)
    lc_df = lc_df[lc_df["source_id"].isin(plot_target_ids)]
    grouped = {sid: grp for sid, grp in lc_df.groupby("source_id", sort=False)}

    plot_tasks: list[tuple[dict[str, Any], pd.DataFrame, str, dict[str, Any]]] = []
    for row in work_df.head(max_plots).to_dict(orient="records"):
        sid = str(row["source_id"])
        star_lc = grouped.get(sid)
        if star_lc is not None and not star_lc.empty:
            plot_tasks.append((row, star_lc, str(plots_dir / f"{sid}.png"), config))

    n_plot_workers = min(
        int(perf_cfg.get("plot_workers", 12)),
        max(1, (os.cpu_count() or 4) - 1),
        max(1, len(plot_tasks)),
    )

    saved_map: dict[str, str] = {}
    if n_plot_workers > 1 and len(plot_tasks) >= 4:
        logger.info("Rendering %d diagnostic plots across %d CPU workers...", len(plot_tasks), n_plot_workers)
        with ProcessPoolExecutor(max_workers=n_plot_workers) as executor:
            futures = [executor.submit(_plot_worker, t) for t in plot_tasks]
            for fut in tqdm(as_completed(futures), total=len(futures), desc="Generating vetting plots", unit="star"):
                sid, pth = fut.result()
                saved_map[sid] = pth
    else:
        for t in tqdm(plot_tasks, desc="Generating vetting plots", unit="star"):
            sid, pth = _plot_worker(t)
            saved_map[sid] = pth

    work_df["plot_path"] = [saved_map.get(str(sid), "") for sid in work_df["source_id"]]
    work_df.to_csv(vetted_csv_path, index=False)

    novel_count = int(work_df["is_novel_candidate"].sum()) if "is_novel_candidate" in work_df.columns else len(work_df)
    stats = VettingStats(
        candidates_vetted=len(work_df),
        novel_candidates=novel_count,
        catalog_matches=match_counts,
        plots_generated=len(saved_map),
        vetted_csv_path=vetted_csv_path,
        plots_dir=plots_dir,
    )
    logger.info(
        "Vetting complete: %d candidates vetted, %d novel, %d plots saved to %s",
        stats.candidates_vetted,
        stats.novel_candidates,
        stats.plots_generated,
        plots_dir,
    )
    return work_df, stats
